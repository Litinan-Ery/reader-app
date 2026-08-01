"""Voice recording analysis utilities.

Analyzes audio recordings for silence, noise, clipping, and overall
suitability for voice profile creation. All functions use numpy for
frame-based analysis and handle edge cases (empty audio, zero peak).
"""

import math
import numpy as np


def _compute_frames(audio, sample_rate, frame_ms=25, hop_ms=10):
    """Split audio into overlapping frames.

    Args:
        audio: 1-D numpy array of float samples in [-1, 1].
        sample_rate: Sample rate in Hz.
        frame_ms: Frame duration in milliseconds.
        hop_ms: Hop duration in milliseconds.

    Returns:
        (frames, frame_len, hop_len) where frames is (num_frames, frame_len).
    """
    if len(audio) == 0:
        return np.empty((0, 0)), 0, 0

    frame_len = int(sample_rate * frame_ms / 1000.0)
    hop_len = int(sample_rate * hop_ms / 1000.0)

    if frame_len == 0:
        frame_len = 1
    if hop_len == 0:
        hop_len = 1

    num_frames = max(1, (len(audio) - frame_len) // hop_len + 1)
    if num_frames <= 0 or frame_len <= 0:
        return np.empty((0, 0)), frame_len, hop_len

    indices = np.arange(num_frames)[:, None] * hop_len + np.arange(frame_len)
    if indices.size == 0:
        return np.empty((0, 0)), frame_len, hop_len

    frames = np.take(audio, indices.ravel(), mode="clip").reshape(
        num_frames, frame_len
    )
    return frames, frame_len, hop_len


def _db(x, eps=1e-12):
    """Convert amplitude to decibels, clamping very small values."""
    return 20.0 * math.log10(max(abs(x), eps))


def detect_silence(audio, sample_rate, threshold_db=-40, min_duration_ms=500):
    """Detect silent regions in audio.

    Args:
        audio: 1-D numpy array of float samples in [-1, 1].
        sample_rate: Sample rate in Hz.
        threshold_db: Energy threshold in dBFS below which a frame is
            considered silent.
        min_duration_ms: Minimum contiguous silence duration (ms) to report.

    Returns:
        List of (start_sample, end_sample) tuples for each silent region.
    """
    if len(audio) == 0:
        return []

    frames, frame_len, hop_len = _compute_frames(audio, sample_rate)
    if frames.size == 0 or frame_len == 0:
        return []

    # RMS energy per frame in dB
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms + 1e-12)

    silent_mask = rms_db < threshold_db

    # Find contiguous silent runs
    min_frames = max(1, int(min_duration_ms / 1000.0 * sample_rate / hop_len))
    silent_regions = []
    in_silence = False
    start_frame = 0

    for i, silent in enumerate(silent_mask):
        if silent and not in_silence:
            in_silence = True
            start_frame = i
        elif not silent and in_silence:
            duration_frames = i - start_frame
            if duration_frames >= min_frames:
                start_sample = start_frame * hop_len
                end_sample = min(i * hop_len + frame_len, len(audio))
                silent_regions.append((int(start_sample), int(end_sample)))
            in_silence = False

    if in_silence:
        duration_frames = len(silent_mask) - start_frame
        if duration_frames >= min_frames:
            start_sample = start_frame * hop_len
            end_sample = len(audio)
            silent_regions.append((int(start_sample), int(end_sample)))

    return silent_regions


def estimate_noise_level(audio, sample_rate):
    """Estimate the noise floor in dBFS.

    Uses the bottom 10th percentile of frame RMS energies as the noise
    estimate, which is robust to speech and transient content.

    Args:
        audio: 1-D numpy array of float samples in [-1, 1].
        sample_rate: Sample rate in Hz.

    Returns:
        Noise level in dBFS (float).
    """
    if len(audio) == 0:
        return -96.0  # nominal silence floor

    frames, frame_len, hop_len = _compute_frames(audio, sample_rate)
    if frames.size == 0:
        return -96.0

    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    # Bottom 10th percentile
    percentile = np.percentile(rms, 10.0)
    if percentile <= 0:
        return -96.0

    return float(20.0 * math.log10(percentile))


def detect_clipping(audio, threshold=0.98):
    """Detect clipping (samples that hit the maximum amplitude).

    Args:
        audio: 1-D numpy array of float samples in [-1, 1].
        threshold: Absolute sample value above which a sample is
            considered clipped.

    Returns:
        Clip ratio (float in [0, 1]), i.e. fraction of samples that
        are clipped.
    """
    if len(audio) == 0:
        return 0.0

    abs_vals = np.abs(audio)
    clipped = np.sum(abs_vals >= threshold)
    return float(clipped / len(audio))


def analyze_recording(file_path):
    """Analyze a voice recording for quality and suitability.

    Loads the audio file via soundfile and computes:
    - duration_sec
    - sample_rate
    - silence_ratio (fraction of audio that is silent)
    - noise_db (estimated noise floor)
    - clipping_ratio
    - peak_db, rms_db
    - is_suitable (boolean): duration >= 30s, silence < 30%,
      noise < -30 dB, clipping < 1%

    Args:
        file_path: Path to an audio file (WAV, FLAC, etc.).

    Returns:
        dict with analysis results.
    """
    import soundfile as sf

    try:
        info = sf.info(file_path)
        audio, sample_rate = sf.read(file_path, dtype="float32", always_2d=False)
    except Exception as exc:
        return {
            "duration_sec": 0.0,
            "sample_rate": 0,
            "silence_ratio": 1.0,
            "noise_db": -96.0,
            "clipping_ratio": 0.0,
            "peak_db": -96.0,
            "rms_db": -96.0,
            "is_suitable": False,
            "error": str(exc),
        }

    # Convert to mono if multi-channel
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1)

    duration_sec = float(len(audio) / sample_rate) if sample_rate > 0 else 0.0

    # Peak and RMS
    if len(audio) == 0:
        peak_db = -96.0
        rms_db = -96.0
        silence_ratio = 1.0
        noise_db = -96.0
        clip_ratio = 0.0
    else:
        peak_val = float(np.max(np.abs(audio)))
        peak_db = _db(peak_val) if peak_val > 1e-12 else -96.0

        rms_val = float(np.sqrt(np.mean(audio ** 2)))
        rms_db = _db(rms_val) if rms_val > 1e-12 else -96.0

        # Silence regions
        silent_regions = detect_silence(audio, sample_rate, threshold_db=-40)
        total_silence = sum(end - start for start, end in silent_regions)
        silence_ratio = total_silence / len(audio) if len(audio) > 0 else 1.0

        # Noise floor
        noise_db = estimate_noise_level(audio, sample_rate)

        # Clipping
        clip_ratio = detect_clipping(audio)

    # Suitability checks
    is_suitable = (
        duration_sec >= 30.0
        and silence_ratio < 0.3
        and noise_db < -30.0
        and clip_ratio < 0.01
    )

    return {
        "duration_sec": duration_sec,
        "sample_rate": int(sample_rate),
        "silence_ratio": float(silence_ratio),
        "noise_db": float(noise_db),
        "clipping_ratio": float(clip_ratio),
        "peak_db": float(peak_db),
        "rms_db": float(rms_db),
        "is_suitable": is_suitable,
        "error": None,
    }
