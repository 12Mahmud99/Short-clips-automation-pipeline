"""Dynamic hashtag generation based on audio analysis.

Analyzes tempo, energy profile, and spectral characteristics to guess
genre/mood and generate relevant TikTok hashtags per clip.
"""

from __future__ import annotations

import math
import statistics
import subprocess
import tempfile
import wave
from pathlib import Path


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

    import struct

    if sample_width == 2:
        fmt = f"<{n_frames * n_channels}h"
        samples = list(struct.unpack(fmt, raw[: struct.calcsize(fmt)]))
    else:
        raise ValueError(f"Unsupported sample width: {sample_width}")

    if n_channels > 1:
        mono = [
            sum(samples[i::n_channels]) / n_channels
            for i in range(n_frames)
        ]
    else:
        mono = samples

    max_val = float(1 << (8 * sample_width - 1))
    mono = [s / max_val for s in mono]

    return mono, frame_rate


def _rms_windows(
    samples: list[float], sample_rate: int, window_ms: int = 100
) -> list[tuple[float, float]]:
    """Compute RMS energy for each window_ms window. Returns (time, rms)."""
    window_size = max(1, int(sample_rate * window_ms / 1000.0))
    frames: list[tuple[float, float]] = []
    for offset in range(0, len(samples), window_size):
        window = samples[offset : offset + window_size]
        if not window:
            break
        mean_square = sum(s * s for s in window) / len(window)
        rms = math.sqrt(mean_square)
        time = offset / sample_rate
        frames.append((time, rms))
    return frames


def _detect_onsets(
    frames: list[tuple[float, float]],
    threshold_factor: float = 1.6,
    min_gap_ms: int = 120,
) -> list[float]:
    """Detect onset times where energy sharply increases."""
    if len(frames) < 3:
        return []

    rms_values = [r for _, r in frames]
    mean_rms = statistics.mean(rms_values)
    std_rms = statistics.stdev(rms_values) if len(rms_values) > 1 else 0.0
    threshold = mean_rms + threshold_factor * std_rms

    min_gap_frames = max(1, int(min_gap_ms / 100.0))
    onsets: list[float] = []
    last_onset = -min_gap_frames

    for i in range(1, len(frames)):
        if i - last_onset < min_gap_frames:
            continue
        if rms_values[i] > threshold and rms_values[i] > rms_values[i - 1]:
            onsets.append(frames[i][0])
            last_onset = i

    return onsets


def _estimate_tempo(onsets: list[float], duration: float) -> float:
    """Estimate BPM from onset intervals."""
    if len(onsets) < 2:
        return 90.0  # default moderate tempo

    intervals = [
        onsets[i + 1] - onsets[i] for i in range(len(onsets) - 1)
    ]
    intervals = [iv for iv in intervals if iv > 0.1]

    if not intervals:
        return 90.0

    median_interval = statistics.median(intervals)
    if median_interval <= 0:
        return 90.0

    bpm = 60.0 / median_interval

    # Normalize to reasonable range (60-180 BPM)
    while bpm < 60:
        bpm *= 2
    while bpm > 180:
        bpm /= 2

    return round(bpm, 1)


def _spectral_brightness(
    samples: list[float], sample_rate: int, window_ms: int = 100
) -> float:
    """Estimate spectral brightness (higher = brighter/more high-frequency)."""
    window_size = max(1, int(sample_rate * window_ms / 1000.0))
    if len(samples) < window_size * 2:
        return 0.5

    # Use zero-crossing rate as a proxy for brightness
    crossings = 0
    total = 0
    for i in range(0, len(samples) - 1, max(1, window_size // 4)):
        window = samples[i : i + window_size]
        for j in range(len(window) - 1):
            if window[j] * window[j + 1] < 0:
                crossings += 1
            total += 1

    if total == 0:
        return 0.5

    return min(1.0, crossings / total * 10)


def _energy_profile(
    frames: list[tuple[float, float]]
) -> tuple[float, float, float]:
    """Return (mean, peak_ratio, variance) of energy."""
    if not frames:
        return 0.0, 0.0, 0.0

    rms_values = [r for _, r in frames]
    mean = statistics.mean(rms_values)
    peak = max(rms_values)
    peak_ratio = peak / mean if mean > 0 else 0.0
    variance = statistics.variance(rms_values) if len(rms_values) > 1 else 0.0
    return mean, peak_ratio, variance


# Hashtag categories
TEMPO_HASHTAGS: dict[str, list[str]] = {
    "slow": ["#chill", "#relaxing", "#slow", "#mood", "#night"],
    "moderate": ["#groove", "#rhythm", "#beat", "#dance", "#vibe"],
    "fast": ["#energetic", "#upbeat", "#fast", "#hype", "#party"],
}

ENERGY_HASHTAGS: dict[str, list[str]] = {
    "low": ["#chillhop", "#lofi", "#ambient", "#calm", "#study"],
    "medium": ["#music", "#song", "#cover", "#acoustic", "#live"],
    "high": ["#edm", "#trap", "#bass", "#drop", "#festival"],
}

BRIGHTNESS_HASHTAGS: dict[str, list[str]] = {
    "dark": ["#moody", "#dark", "#emotional", "#sad", "#deep"],
    "neutral": ["#pop", "#indie", "#alternative", "#rock", "#hiphop"],
    "bright": ["#happy", "#summer", "#tropical", "#bright", "#feelgood"],
}

PLATFORM_HASHTAGS: dict[str, list[str]] = {
    "tiktok": ["#tiktok", "#fyp", "#foryou", "#viral"],
    "youtube_shorts": ["#shorts", "#youtube", "#youtubeshorts"],
    "instagram_reels": ["#reels", "#instagram", "#explore"],
}

GENERIC_TRENDING: list[str] = ["#music", "#newmusic", "#trending", "#audio"]


def classify_tempo(bpm: float) -> str:
    if bpm < 85:
        return "slow"
    if bpm < 120:
        return "moderate"
    return "fast"


def classify_energy(peak_ratio: float) -> str:
    if peak_ratio < 2.5:
        return "low"
    if peak_ratio < 5.0:
        return "medium"
    return "high"


def classify_brightness(value: float) -> str:
    if value < 0.3:
        return "dark"
    if value < 0.7:
        return "neutral"
    return "bright"


def generate_hashtags(
    video_path: str,
    platform: str = "tiktok",
    num_hashtags: int = 8,
) -> list[str]:
    """Generate dynamic hashtags based on audio analysis.

    Analyzes tempo, energy, and brightness to select genre/mood hashtags,
    plus platform-specific and trending hashtags.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        wav_path = str(Path(tmpdir) / "audio.wav")
        extract_audio(video_path, wav_path)

        samples, sample_rate = _read_wav_frames(wav_path)
        if not samples:
            return PLATFORM_HASHTAGS.get(platform, ["#music"])[:num_hashtags]

        duration = len(samples) / sample_rate
        frames = _rms_windows(samples, sample_rate)
        onsets = _detect_onsets(frames)
        bpm = _estimate_tempo(onsets, duration)
        tempo_class = classify_tempo(bpm)

        _mean_rms, peak_ratio, _variance = _energy_profile(frames)
        energy_class = classify_energy(peak_ratio)

        brightness = _spectral_brightness(samples, sample_rate)
        brightness_class = classify_brightness(brightness)

        # Select hashtags from each category
        selected: list[str] = []
        selected.extend(TEMPO_HASHTAGS[tempo_class][:2])
        selected.extend(ENERGY_HASHTAGS[energy_class][:2])
        selected.extend(BRIGHTNESS_HASHTAGS[brightness_class][:2])
        selected.extend(PLATFORM_HASHTAGS.get(platform, ["#music"])[:3])
        selected.extend(GENERIC_TRENDING[:2])

        # Deduplicate while preserving order
        seen: set[str] = set()
        deduped: list[str] = []
        for tag in selected:
            if tag not in seen:
                seen.add(tag)
                deduped.append(tag)

        return deduped[:num_hashtags]
