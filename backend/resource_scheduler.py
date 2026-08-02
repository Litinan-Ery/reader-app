"""Unified resource scheduler for GPU memory budget across TTS + Vision models.

Provides:
- MemoryBudget: track available/used memory with 24 GB steady / 36 GB peak limits.
- Priority queue: TTS (priority 0) > Vision (priority 1).
- Pre-emption: if memory pressure, pause vision and free memory for TTS.
- Background monitor: psutil-based check every 5 s; triggers GC when >90 % usage.
- Thread-safe via threading.Lock.
"""

from __future__ import annotations

import gc
import logging
import threading
import time
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from queue import PriorityQueue
from typing import Any, Callable, Optional

from backend.config import (
    AUDIO_BUFFER_SECONDS,
    PRE_GENERATE_SEGMENTS,
    PRE_FETCH_IMAGE_BLOCKS,
)

logger = logging.getLogger("reader.scheduler")

# ---------------------------------------------------------------------------
# Constants (can be overridden via env / config)
# ---------------------------------------------------------------------------
STEADY_STATE_GB = 24.0          # normal operating memory ceiling (GB)
PEAK_GB = 36.0                  # absolute burst ceiling (GB)
_GB_TO_MB = 1024.0

STEADY_STATE_MB = int(STEADY_STATE_GB * _GB_TO_MB)
PEAK_MB = int(PEAK_GB * _GB_TO_MB)

# Estimated per-model memory footprints (can be tuned)
TTS_MEMORY_ESTIMATE_MB = 4096   # ~4 GB for Qwen3-TTS 0.6B (warm)
TTS_HQ_MEMORY_ESTIMATE_MB = 8192  # ~8 GB for Qwen3-TTS 1.7B
VISION_MEMORY_ESTIMATE_MB = 6144   # ~6 GB for Gemma4 Vision

MONITOR_INTERVAL_SEC = 5        # how often the monitor thread runs
MEMORY_PRESSURE_THRESHOLD = 0.90  # 90 % → trigger GC


# ---------------------------------------------------------------------------
# Priority
# ---------------------------------------------------------------------------
class ModelPriority(IntEnum):
    """Lower numeric value = higher dispatch priority."""
    TTS = 0
    VISION = 1


# ---------------------------------------------------------------------------
# Inference request
# ---------------------------------------------------------------------------
@dataclass(order=True)
class InferenceRequest:
    """A prioritized inference job.

    The PriorityQueue uses the *first* field for ordering, so we place
    ``priority`` before the insertion counter to keep stable FIFO within the
    same priority level.
    """
    priority: int
    counter: int
    model_type: str = field(compare=False)
    memory_needed_mb: int = field(compare=False)
    callback: Callable[[], Any] = field(compare=False, repr=False)
    metadata: dict[str, Any] = field(default_factory=dict, compare=False)


# ---------------------------------------------------------------------------
# MemoryBudget
# ---------------------------------------------------------------------------
class MemoryBudget:
    """Thread-safe GPU / system memory budget tracker.

    Enforces a *steady* limit for normal operation and an absolute *peak*
    limit that can be used temporarily.
    """

    def __init__(self, steady_mb: int = STEADY_STATE_MB,
                 peak_mb: int = PEAK_MB) -> None:
        self._steady_mb = steady_mb
        self._peak_mb = peak_mb
        self._used_mb: int = 0
        self._lock = threading.Lock()

    # -- properties ---------------------------------------------------------

    @property
    def available_steady_mb(self) -> int:
        with self._lock:
            return max(0, self._steady_mb - self._used_mb)

    @property
    def available_peak_mb(self) -> int:
        with self._lock:
            return max(0, self._peak_mb - self._used_mb)

    @property
    def used_mb(self) -> int:
        with self._lock:
            return self._used_mb

    @property
    def usage_ratio(self) -> float:
        with self._lock:
            if self._steady_mb == 0:
                return 1.0
            return self._used_mb / self._steady_mb

    # -- allocation ---------------------------------------------------------

    def can_allocate(self, amount_mb: int, *,
                     allow_peak: bool = False) -> bool:
        """Return True if *amount_mb* can fit within the budget.

        When *allow_peak* is True the peak ceiling is used; otherwise the
        steady-state ceiling applies.
        """
        limit = self._peak_mb if allow_peak else self._steady_mb
        with self._lock:
            return (self._used_mb + amount_mb) <= limit

    def allocate(self, amount_mb: int, *,
                 allow_peak: bool = False) -> bool:
        """Atomically reserve *amount_mb*.  Returns True on success."""
        limit = self._peak_mb if allow_peak else self._steady_mb
        with self._lock:
            if (self._used_mb + amount_mb) > limit:
                return False
            self._used_mb += amount_mb
            logger.debug("allocated %d MB  (used=%d/%d MB peak=%d)",
                         amount_mb, self._used_mb, self._steady_mb,
                         self._peak_mb)
            return True

    def free(self, amount_mb: int) -> None:
        """Return memory to the pool (floor at 0)."""
        with self._lock:
            self._used_mb = max(0, self._used_mb - amount_mb)
            logger.debug("freed %d MB  (used=%d MB)", amount_mb, self._used_mb)

    def reset(self) -> None:
        """Zero the used counter (e.g. after a full model unload)."""
        with self._lock:
            self._used_mb = 0


# ---------------------------------------------------------------------------
# ResourceScheduler
# ---------------------------------------------------------------------------
class ResourceScheduler:
    """Central orchestrator for GPU memory across TTS and Vision models.

    - Accepts ``InferenceRequest`` items via ``submit()``.
    - Processes them in priority order (TTS first).
    - Can pre-empt the Vision model when TTS needs memory.
    - Runs a background monitor thread for GC / pressure detection.

    Typical usage::

        scheduler = ResourceScheduler()
        scheduler.start()

        # Submit a TTS job
        scheduler.submit(InferenceRequest(
            priority=ModelPriority.TTS, counter=0,
            model_type="tts", memory_needed_mb=4096,
            callback=my_tts_fn,
        ))

        scheduler.stop()
    """

    def __init__(self, budget: MemoryBudget | None = None) -> None:
        self._budget = budget or MemoryBudget()
        self._queue: PriorityQueue[InferenceRequest] = PriorityQueue()
        self._counter: int = 0
        self._counter_lock = threading.Lock()

        # Pre-emption state
        self._vision_active = False
        self._vision_preempted = False
        self._vision_preempt_lock = threading.Lock()
        self._vision_free_cb: Callable[[], Any] | None = None

        # Monitor thread
        self._monitor_thread: threading.Thread | None = None
        self._monitor_stop = threading.Event()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def budget(self) -> MemoryBudget:
        return self._budget

    @property
    def vision_preempted(self) -> bool:
        with self._vision_preempt_lock:
            return self._vision_preempted

    def register_vision_free_callback(self, cb: Callable[[], Any]) -> None:
        """Register a callback that the scheduler calls when vision must
        yield its memory (e.g. ``vision_engine.free_memory()``)."""
        self._vision_free_cb = cb

    def submit(self, request: InferenceRequest) -> None:
        """Enqueue an inference request."""
        self._queue.put(request)
        logger.debug("queued %s request (mem=%d MB, prio=%d)",
                     request.model_type, request.memory_needed_mb,
                     request.priority)

    # ------------------------------------------------------------------
    # Pre-emption
    # ------------------------------------------------------------------

    def preempt_vision(self) -> bool:
        """Force the Vision model to free its memory for TTS.

        Returns True if vision was successfully pre-empted.
        """
        with self._vision_preempt_lock:
            if not self._vision_active or self._vision_preempted:
                return self._vision_preempted
            self._vision_preempted = True

        logger.info("pre-empting vision model (memory pressure)")
        if self._vision_free_cb is not None:
            try:
                self._vision_free_cb()
            except Exception:
                logger.exception("vision free callback failed")

        # Return estimated vision memory to the pool
        self._budget.free(VISION_MEMORY_ESTIMATE_MB)
        self._vision_active = False
        return True

    def resume_vision(self) -> bool:
        """Re-activate vision after pre-emption, if memory permits."""
        with self._vision_preempt_lock:
            if not self._vision_preempted:
                return False
            # Check if enough memory is available to bring vision back
            if not self._budget.can_allocate(VISION_MEMORY_ESTIMATE_MB):
                logger.debug("not enough memory to resume vision yet")
                return False
            self._vision_preempted = False

        if self._budget.allocate(VISION_MEMORY_ESTIMATE_MB):
            self._vision_active = True
            logger.info("vision model resumed")
            return True
        return False

    # ------------------------------------------------------------------
    # Dispatch loop (run in its own thread)
    # ------------------------------------------------------------------

    def _dispatch_loop(self) -> None:
        """Continuously process queued inference requests."""
        logger.info("dispatch loop started")
        while not self._monitor_stop.is_set():
            try:
                # Block up to 1 s for the next request
                request = self._queue.get(timeout=1.0)
            except Exception:
                # queue.Empty from the stdlib queue module
                continue

            try:
                self._handle_request(request)
            except Exception:
                logger.exception("error handling %s request", request.model_type)
            finally:
                self._queue.task_done()

        logger.info("dispatch loop stopped")

    def _handle_request(self, request: InferenceRequest) -> None:
        """Process a single inference request."""
        needed = request.memory_needed_mb

        # --- TTS always gets priority; pre-empt vision if needed ---
        if request.priority == ModelPriority.TTS:
            if not self._budget.can_allocate(needed):
                # Try peak ceiling first
                if not self._budget.can_allocate(needed, allow_peak=True):
                    logger.warning("TTS memory pressure — pre-empting vision")
                    self.preempt_vision()
                # Attempt allocation again
                if not self._budget.can_allocate(needed, allow_peak=True):
                    logger.error("TTS request cannot be satisfied (%d MB needed, "
                                 "%d MB available peak)",
                                 needed, self._budget.available_peak_mb)
                    return
            ok = self._budget.allocate(needed, allow_peak=True)
        else:
            # Vision: only allocate if steady budget has room
            if not self._budget.can_allocate(needed):
                logger.debug("vision request deferred (not enough steady memory)")
                # Re-queue at end of vision priority level
                self._queue.put(request)
                return
            ok = self._budget.allocate(needed)

        if not ok:
            logger.error("allocation failed for %s (%d MB)", request.model_type, needed)
            return

        # Track vision active state
        if request.model_type == "vision":
            with self._vision_preempt_lock:
                self._vision_active = True

        # --- Execute inference ---
        try:
            result = request.callback()
        except Exception:
            logger.exception("inference callback failed for %s", request.model_type)
            raise
        finally:
            # Free model memory after inference
            self._budget.free(needed)
            if request.model_type == "vision":
                with self._vision_preempt_lock:
                    self._vision_active = False

        # The result is owned by the caller; we do not store it here.
        _ = result

    # ------------------------------------------------------------------
    # Background monitor
    # ------------------------------------------------------------------

    def _monitor_loop(self) -> None:
        """Periodically check system memory and trigger GC under pressure."""
        logger.info("monitor thread started (interval=%ds, threshold=%.0f%%)",
                    MONITOR_INTERVAL_SEC, MEMORY_PRESSURE_THRESHOLD * 100)

        # Lazy import so the module remains importable without psutil.
        try:
            import psutil
        except ImportError:
            logger.warning("psutil not available; monitor disabled")
            return

        while not self._monitor_stop.is_set():
            try:
                vmem = psutil.virtual_memory()
                ratio = vmem.percent / 100.0

                if ratio >= MEMORY_PRESSURE_THRESHOLD:
                    logger.warning(
                        "memory pressure: %.1f %% (total=%d MB, available=%d MB)",
                        vmem.percent, vmem.total // (1024 * 1024),
                        vmem.available // (1024 * 1024),
                    )
                    # Force garbage collection
                    collected = gc.collect()
                    logger.info("gc.collect() freed %d objects", collected)

                    # If still under pressure, trigger pre-emption of vision
                    if ratio >= 0.95:
                        self.preempt_vision()

            except Exception:
                logger.exception("monitor loop error")

            self._monitor_stop.wait(timeout=MONITOR_INTERVAL_SEC)

        logger.info("monitor thread stopped")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the dispatch worker and background monitor."""
        # Dispatch worker
        t = threading.Thread(target=self._dispatch_loop, daemon=True,
                             name="scheduler-dispatch")
        t.start()

        # Monitor
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop, daemon=True,
            name="scheduler-monitor",
        )
        self._monitor_thread.start()

        logger.info("ResourceScheduler started (steady=%d MB, peak=%d MB)",
                    STEADY_STATE_MB, PEAK_MB)

    def stop(self, timeout: float = 3.0) -> None:
        """Signal shutdown and join background threads."""
        self._monitor_stop.set()
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=timeout)
        logger.info("ResourceScheduler stopped")


# ---------------------------------------------------------------------------
# Singleton convenience
# ---------------------------------------------------------------------------
_scheduler: ResourceScheduler | None = None
_scheduler_lock = threading.Lock()


def get_scheduler() -> ResourceScheduler:
    """Return the process-wide ResourceScheduler singleton, creating it
    on first access."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    with _scheduler_lock:
        if _scheduler is None:
            _scheduler = ResourceScheduler()
            _scheduler.start()
        return _scheduler
