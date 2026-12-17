"""Auto clip detection based on audio energy, beats, and loopability.

Designed for music videos: finds high-energy sections (drops/choruses),
proposes 30s-110s windows around them, and prefers clips where the end
audio matches the start (good for TikTok auto-loop).
"""

from __future__ import annotations

import math
import statistics
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import NamedTuple


class AudioFrame(NamedTuple):
    time: float
    rms: float


class ClipSuggestion(NamedTuple):
    start: float
    end: float
    duration: float
    score: float
    reason: str


def extract_audio(video_path: str, wav_path: str) -> None:
    """Extract mono WAV audio from video at 22050 Hz for analysis."""
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        video_path,
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "22050",
        "-ac",
        "1",
        wav_path,
    ]
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extraction failed: {result.stderr}")


def _read_wav_frames(wav_path: str) -> tuple[list[float], int]:
    """Read WAV file and return (samples, sample_rate)."""
    with wave.open(wav_path, "rb") as wav:
        n_channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        frame_rate = wav.getframerate()
        n_frames = wav.getnframes()
        raw = wav.readframes(n_frames)

    if sample_width == 2:
        import struct

        fmt = f"<{n_frames * n_channels}h"
        samples = list(struct.unpack(fmt, raw[: struct.calcsize(fmt)]))
    else:
        raise ValueError(f"Unsupported sample width: {sample_width}")

    # Convert to mono by averaging channels
    if n_channels > 1:
        mono = [
            sum(samples[i::n_channels]) / n_channels
            for i in range(n_frames)
        ]
    else:
        mono = samples

    # Normalize to [-1.0, 1.0]
    max_val = float(1 << (8 * sample_width - 1))
    mono = [s / max_val for s in mono]

    return mono, frame_rate


def analyze_energy(
    wav_path: str, window_ms: int = 100
) -> list[AudioFrame]:
    """Compute RMS energy for each window_ms window."""
    samples, sample_rate = _read_wav_frames(wav_path)
    if not samples:
        return []

    window_size = max(1, int(sample_rate * window_ms / 1000.0))
    frames: list[AudioFrame] = []

    for offset in range(0, len(samples), window_size):
        window = samples[offset : offset + window_size]
        if not window:
            break
        mean_square = sum(s * s for s in window) / len(window)
        rms = math.sqrt(mean_square)
        time = offset / sample_rate
        frames.append(AudioFrame(time=time, rms=rms))

    return frames


def _smooth(frames: list[AudioFrame], kernel_size: int = 5) -> list[float]:
    """Simple moving average smoothing of RMS values."""
    if kernel_size < 1:
        return [f.rms for f in frames]
    rms_values = [f.rms for f in frames]
    half = kernel_size // 2
    smoothed: list[float] = []
    for i in range(len(rms_values)):
        start = max(0, i - half)
        end = min(len(rms_values), i + half + 1)
        smoothed.append(statistics.mean(rms_values[start:end]))
    return smoothed


def find_peaks(
    frames: list[AudioFrame],
    min_distance_ms: int = 1000,
    prominence: float = 0.15,
) -> list[AudioFrame]:
    """Find local maxima in the energy curve that stand out from neighbors."""
    if len(frames) < 3:
        return list(frames)

    smoothed = _smooth(frames, kernel_size=5)
    rms_values = [f.rms for f in frames]
    max_rms = max(rms_values) if rms_values else 0.0
    if max_rms <= 0:
        return []

    min_distance_frames = max(1, int(min_distance_ms / 100.0))  # 100ms windows
    threshold = max_rms * prominence

    peaks: list[AudioFrame] = []
    last_peak_index = -min_distance_frames

    for i in range(1, len(frames) - 1):
        if i - last_peak_index < min_distance_frames:
            continue
        if (
            smoothed[i] >= smoothed[i - 1]
            and smoothed[i] >= smoothed[i + 1]
            and smoothed[i] > threshold
        ):
            peaks.append(frames[i])
            last_peak_index = i

    return peaks


def _loopability_score(
    samples: list[float],
    sample_rate: int,
    start: float,
    end: float,
    overlap_seconds: float = 2.0,
) -> float:
    """Score how well the end of a clip matches the start (TikTok auto-loop).

    Returns 0.0-1.0 where higher means better loopability.
    """
    if end - start < overlap_seconds * 2:
        return 0.0

    n_overlap = int(overlap_seconds * sample_rate)
    start_idx = int(start * sample_rate)
    end_idx = int(end * sample_rate)

    if start_idx + n_overlap > len(samples) or end_idx - n_overlap < 0:
        return 0.0

    head = samples[start_idx : start_idx + n_overlap]
    tail = samples[end_idx - n_overlap : end_idx]

    if len(head) != len(tail) or not head:
        return 0.0

    mean_h = sum(head) / len(head)
    mean_t = sum(tail) / len(tail)

    num = sum((h - mean_h) * (t - mean_t) for h, t in zip(head, tail))
    den_h = math.sqrt(sum((h - mean_h) ** 2 for h in head))
    den_t = math.sqrt(sum((t - mean_t) ** 2 for t in tail))

    if den_h == 0 or den_t == 0:
        return 0.0

    correlation = num / (den_h * den_t)
    # Clamp to [0, 1] - negative correlation is not loopable
    return max(0.0, min(1.0, correlation))


def suggest_clips(
    video_path: str,
    min_duration: float = 30.0,
    max_duration: float = 110.0,
    num_suggestions: int = 3,
    loop_overlap_seconds: float = 2.0,
) -> list[ClipSuggestion]:
    """Propose TikTok-ready clip ranges based on audio energy and loopability.

    Strategy:
    1. Extract audio and compute RMS energy over time
    2. Find energy peaks (potential drops/choruses)
    3. For each peak, build a window centered on it within duration limits
    4. Score by energy level + loopability
    5. Return top suggestions sorted by score
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        wav_path = str(Path(tmpdir) / "audio.wav")
        extract_audio(video_path, wav_path)

        samples, sample_rate = _read_wav_frames(wav_path)
        if not samples:
            return []

        duration = len(samples) / sample_rate
        if duration < min_duration:
            return []

        frames = analyze_energy(wav_path)
        if not frames:
            return []

        peaks = find_peaks(frames, min_distance_ms=2000, prominence=0.10)

        # If no clear peaks, fall back to uniform energy-based sampling
        if not peaks:
            # Use overall high-energy regions
            step = max(1.0, (duration - min_duration) / max(1, num_suggestions - 1))
            peaks = [
                AudioFrame(time=min(i * step, duration - min_duration), rms=0.0)
                for i in range(num_suggestions)
            ]

        suggestions: list[ClipSuggestion] = []

        for peak in peaks:
            peak_time = peak.time

            # Try different window sizes centered on the peak
            best_for_peak: ClipSuggestion | None = None

            for target_duration in [min_duration, 45.0, 60.0, 90.0, max_duration]:
                if target_duration > duration:
                    continue
                target_duration = max(target_duration, min_duration)
                target_duration = min(target_duration, max_duration)

                half = target_duration / 2.0
                start = max(0.0, peak_time - half)
                end = start + target_duration
                if end > duration:
                    end = duration
                    start = max(0.0, end - target_duration)

                if end - start < min_duration:
                    continue

                # Energy score: average RMS in the window
                window_rms_values = [
                    f.rms for f in frames if start <= f.time <= end
                ]
                energy_score = (
                    statistics.mean(window_rms_values) if window_rms_values else 0.0
                )

                # Loopability score
                loop_score = _loopability_score(
                    samples, sample_rate, start, end, loop_overlap_seconds
                )

                # Combined: energy matters most, loopability is a tiebreaker
                combined = 0.7 * energy_score + 0.3 * loop_score

                candidate = ClipSuggestion(
                    start=round(start, 2),
                    end=round(end, 2),
                    duration=round(end - start, 2),
                    score=round(combined, 4),
                    reason=(
                        f"energy peak at {peak_time:.1f}s, "
                        f"loopability {loop_score:.2f}"
                    ),
                )

                if best_for_peak is None or candidate.score > best_for_peak.score:
                    best_for_peak = candidate

            if best_for_peak is not None:
                suggestions.append(best_for_peak)

        # Deduplicate overlapping suggestions, keep highest score
        suggestions.sort(key=lambda s: s.score, reverse=True)
        deduped: list[ClipSuggestion] = []
        for s in suggestions:
            if all(
                abs(s.start - d.start) > 5.0 or abs(s.end - d.end) > 5.0
                for d in deduped
            ):
                deduped.append(s)
            if len(deduped) >= num_suggestions:
                break

        return deduped
