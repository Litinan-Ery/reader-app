"""Reference segment selector for voice profiles.

Selects the best 8-15 second segments from a voice recording for use as
voice-clone reference material. Scores segments on RMS energy closeness
to -18 dBFS, zero-crossing rate closeness to 0.15, low silence ratio,
and spectral flatness. Uses a sliding window with non-overlapping
selection and a 2x margin between selections.
"""

import math
import numpy as np


def _compute_frames(audio, frame_len, hop_len):
    """Split audio into overlapping frames.

    Returns (num_frames, frame_len) array or empty.
    """
    if len(audio) == 0:
        return np.empty((0, 0))

    num_frames = max(1, (len(audio) - frame_len) // hop_len + 1)
    if num_frames <= 0 or frame_len <= 0:
        return np.empty((0, 0))

    indices = np.arange(num_frames)[:, None] * hop_len + np.arange(frame_len)
    if indices.size == 0:
        return np.empty((0, 0))

    return np.take(audio, indices.ravel(), mode="clip").reshape(
        num_frames, frame_len
    )


def _db(x, eps=1e-12):
    """Amplitude to dB conversion."""
    return 20.0 * math.log10(max(abs(x), eps))


def _rms_db(frame):
    """RMS energy of a frame in dBFS."""
    rms = float(np.sqrt(np.mean(frame ** 2) + 1e-12))
    if rms < 1e-12:
        return -96.0
    return 20.0 * math.log10(rms)


def _zero_crossing_rate(frame):
    """Zero-crossing rate of a frame."""
    if len(frame) < 2:
        return 0.0
    signs = np.sign(frame)
    crossings = np.sum(np.abs(np.diff(signs)) > 0)
    return float(crossings / (len(frame) - 1))


def _spectral_flatness(frame, sample_rate):
    """Spectral flatness (Wiener entropy) of a frame.

    Returns a float in [0, 1]; higher means more noise-like.
    """
    if len(frame) < 8:
        return 0.0

    # Apply Hann window
    window = 0.5 * (1.0 - np.cos(2.0 * math.pi * np.arange(len(frame)) / (len(frame) - 1)))
    windowed = frame * window

    # Compute magnitude spectrum
    spec = np.abs(np.fft.rfft(windowed))
    if len(spec) < 2:
        return 0.0

    # Avoid log(0)
    spec = np.maximum(spec, 1e-12)

    geometric_mean = np.exp(np.mean(np.log(spec)))
    arithmetic_mean = np.mean(spec)

    if arithmetic_mean < 1e-12:
        return 1.0

    flatness = float(geometric_mean / arithmetic_mean)
    return min(flatness, 1.0)


def _silence_ratio_in_window(audio, start, end, sample_rate, threshold_db=-40,
                             frame_ms=25, hop_ms=10):
    """Compute the silence ratio within a window of audio."""
    if end <= start:
        return 1.0

    window = audio[start:end]
    if len(window) == 0:
        return 1.0

    frame_len = int(sample_rate * frame_ms / 1000.0)
    hop_len = int(sample_rate * hop_ms / 1000.0)

    if frame_len < 1:
        frame_len = 1
    if hop_len < 1:
        hop_len = 1

    frames = _compute_frames(window, frame_len, hop_len)
    if frames.size == 0:
        return 1.0 if len(window) > 0 else 0.0

    rms_values = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    rms_db_values = 20.0 * np.log10(rms_values + 1e-12)
    silent_frames = np.sum(rms_db_values < threshold_db)
    return float(silent_frames / len(frames))


def select_reference_segments(audio, sample_rate, min_dur=8.0, max_dur=15.0,
                              max_seg=8):
    """Select the best reference segments for voice cloning.

    Uses a sliding window to score candidate segments and selects the
    top-scoring non-overlapping ones with a 2x margin between them.

    Scoring criteria (each 0-1, higher = better):
    - RMS energy: closer to -18 dBFS ideal
    - Zero-crossing rate: closer to 0.15 ideal
    - Silence ratio: lower is better (< 30% target)
    - Spectral flatness: moderate flatness preferred (not too tonal,
      not too noisy)

    Args:
        audio: 1-D numpy array of float samples in [-1, 1].
        sample_rate: Sample rate in Hz.
        min_dur: Minimum segment duration in seconds.
        max_dur: Maximum segment duration in seconds.
        max_seg: Maximum number of segments to return.

    Returns:
        List of dicts, each with keys:
        - start_sample, end_sample: sample indices
        - score: composite score (float)
        - index: segment rank (0 = best)
        - duration_sec: segment duration
    """
    if len(audio) == 0 or sample_rate <= 0:
        return []

    total_duration = len(audio) / sample_rate
    if total_duration < min_dur:
        return []

    # Window parameters
    window_frames = int(max_dur * sample_rate)
    hop_samples = int(min_dur * sample_rate / 2.0)  # 50% overlap by default

    if window_frames < 1:
        window_frames = len(audio)
    if hop_samples < 1:
        hop_samples = max(1, len(audio) // 10)

    num_windows = max(1, (len(audio) - window_frames) // hop_samples + 1)
    if num_windows <= 0:
        return []

    # Candidate scoring
    candidates = []

    for i in range(num_windows):
        start = i * hop_samples
        end = min(start + window_frames, len(audio))
        actual_dur = (end - start) / sample_rate

        if actual_dur < min_dur:
            continue

        window = audio[start:end]
        if len(window) < 2:
            continue

        # --- RMS score: closer to -18 dBFS is better ---
        rms = float(np.sqrt(np.mean(window ** 2) + 1e-12))
        rms_db_val = 20.0 * math.log10(rms + 1e-12)
        # Distance from -18 dB: max penalty at 30 dB away
        rms_dist = abs(rms_db_val - (-18.0))
        rms_score = max(0.0, 1.0 - rms_dist / 30.0)

        # --- ZCR score: closer to 0.15 is better ---
        zcr = _zero_crossing_rate(window)
        zcr_dist = abs(zcr - 0.15)
        zcr_score = max(0.0, 1.0 - zcr_dist / 0.3)

        # --- Silence ratio score ---
        sil_ratio = _silence_ratio_in_window(
            audio, start, end, sample_rate, threshold_db=-40
        )
        # Lower silence is better; 30% is the cutoff
        if sil_ratio >= 0.3:
            sil_score = 0.0
        else:
            sil_score = 1.0 - (sil_ratio / 0.3)

        # --- Spectral flatness score ---
        # Compute flatness on sub-frames and average
        frame_len = int(0.025 * sample_rate)  # 25 ms
        hop_len = int(0.010 * sample_rate)    # 10 ms
        if frame_len < 4:
            frame_len = 4
        if hop_len < 1:
            hop_len = 1

        frames = _compute_frames(window, frame_len, hop_len)
        if frames.size > 0:
            flatnesses = []
            for j in range(min(len(frames), 50)):  # cap to 50 frames
                flatnesses.append(_spectral_flatness(frames[j], sample_rate))
            if flatnesses:
                avg_flat = float(np.mean(flatnesses))
            else:
                avg_flat = 0.0
        else:
            avg_flat = 0.0

        # Prefer moderate flatness (0.1-0.3 range for speech)
        if avg_flat < 0.05:
            flat_score = 0.3  # too tonal
        elif avg_flat > 0.4:
            flat_score = 0.2  # too noisy
        else:
            # Best around 0.2
            flat_score = 1.0 - abs(avg_flat - 0.2) / 0.3
            flat_score = max(0.0, min(1.0, flat_score))

        # Composite score (weighted)
        composite = (
            0.35 * rms_score
            + 0.25 * zcr_score
            + 0.25 * sil_score
            + 0.15 * flat_score
        )

        candidates.append({
            "start_sample": int(start),
            "end_sample": int(end),
            "score": float(composite),
            "duration_sec": float(actual_dur),
        })

    if not candidates:
        return []

    # Sort by score descending
    candidates.sort(key=lambda c: c["score"], reverse=True)

    # Non-overlapping selection with 2x margin
    margin = int(max_dur * sample_rate * 2.0)  # 2x the max window

    selected = []
    used_intervals = []  # list of (protected_start, protected_end)

    for cand in candidates:
        # Check overlap with existing selections (including margin)
        start_smp = cand["start_sample"]
        end_smp = cand["end_sample"]
        overlaps = False
        for p_start, p_end in used_intervals:
            if start_smp < p_end and end_smp > p_start:
                overlaps = True
                break
        if overlaps:
            continue

        selected.append(cand)
        # Add margin around selected segment
        protected_start = max(0, start_smp - margin)
        protected_end = min(len(audio), end_smp + margin)
        used_intervals.append((protected_start, protected_end))

        if len(selected) >= max_seg:
            break

    # Re-index
    for idx, seg in enumerate(selected):
        seg["index"] = idx

    return selected
