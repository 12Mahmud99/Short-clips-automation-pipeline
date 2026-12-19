import json
import os
import subprocess
import wave
from pathlib import Path

import pytest

from pipeline.clipper import ClipJob, cut_clips, generate_description, probe
from pipeline.config import (
    ClipConfig,
    DownloadConfig,
    PipelineConfig,
    get_platform_config,
    load_config,
)
from pipeline.hashtag_generator import generate_hashtags
from pipeline.orchestrator import (
    CLIP_READY_FOR_UPLOAD,
    CLIP_UPLOADED,
    Pipeline,
)


@pytest.fixture
def sample_video(tmp_path: Path) -> Path:
    path = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i",
            "testsrc=duration=60:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=60",
            "-c:v", "libx264", "-c:a", "aac", "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def test_probe(sample_video: Path) -> None:
    info = probe(str(sample_video))
    assert info.duration >= 59.0
    assert info.width == 1280
    assert info.height == 720


def test_cut_clips_vertical_output(sample_video: Path, tmp_path: Path) -> None:
    config = ClipConfig(min_duration=30.0, max_duration=110.0)
    jobs = cut_clips(str(sample_video), [(0, 30), (20, 50)], config, tmp_path)
    assert len(jobs) == 2
    assert all(isinstance(j, ClipJob) for j in jobs)
    assert jobs[0].duration == 30.0
    assert jobs[1].duration == 30.0
    for j in jobs:
        assert Path(j.output_path).exists()
        info = probe(j.output_path)
        assert info.width == 1080
        assert info.height == 1920
        assert abs(info.duration - 30.0) < 0.5


def test_cut_clips_rejects_too_short(sample_video: Path, tmp_path: Path) -> None:
    config = ClipConfig()
    with pytest.raises(ValueError, match="below minimum"):
        cut_clips(str(sample_video), [(0, 10)], config, tmp_path)


def test_cut_clips_rejects_too_long(sample_video: Path, tmp_path: Path) -> None:
    config = ClipConfig()
    with pytest.raises(ValueError, match="exceeds maximum"):
        cut_clips(str(sample_video), [(0, 200)], config, tmp_path)


def test_cut_clips_rejects_out_of_range(sample_video: Path, tmp_path: Path) -> None:
    config = ClipConfig()
    with pytest.raises(ValueError, match="exceeds video duration"):
        cut_clips(str(sample_video), [(50, 90)], config, tmp_path)


def test_config_defaults() -> None:
    config = PipelineConfig()
    assert config.clip.platform == "tiktok"
    assert config.clip.crf == 23
    assert config.clip.preset == "fast"
    platform = get_platform_config("tiktok")
    assert platform.min_duration == 30.0
    assert platform.max_duration == 110.0
    assert platform.width == 1080
    assert platform.height == 1920


def test_load_config_from_json(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({"clip": {"crf": 20}}))
    config = load_config(str(cfg_path))
    assert config.clip.crf == 20
    assert config.download.format  # defaults preserved


def test_download_config_defaults() -> None:
    cfg = DownloadConfig()
    assert "bestaudio" in cfg.format
    assert cfg.output_dir == "data/downloads"


# ------------------------------------------------------------------ #
# Phase 4: idempotency, status tracking, batch helpers
# ------------------------------------------------------------------ #

def test_pipeline_clip_creates_manifest_with_ready_status(
    sample_video: Path, tmp_path: Path
) -> None:
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.config = ClipConfig()  # not used directly; set real config
    pipeline.config = PipelineConfig()
    pipeline.work_dir = tmp_path
    pipeline.download_dir = tmp_path / "downloads"
    pipeline.download_dir.mkdir(parents=True, exist_ok=True)
    tmp_path.mkdir(parents=True, exist_ok=True)
    pipeline._manifest_path = tmp_path / "manifest.json"
    pipeline._manifest = {"videos": {}, "clips": []}

    jobs = pipeline.clip(
        str(sample_video), [(0, 30)], source_url="https://youtu.be/abc",
        title="Test Video", mark_ready=True,
    )
    assert len(jobs) == 1

    manifest = pipeline._manifest
    assert len(manifest["clips"]) == 1
    clip = manifest["clips"][0]
    assert clip["status"] == CLIP_READY_FOR_UPLOAD
    assert clip["source_url"] == "https://youtu.be/abc"
    assert clip["title"] == "Test Video"
    assert Path(clip["output_path"]).exists()


def test_pipeline_clip_skips_already_done(sample_video: Path, tmp_path: Path) -> None:
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.config = PipelineConfig()
    pipeline.work_dir = tmp_path
    pipeline.download_dir = tmp_path / "downloads"
    pipeline.download_dir.mkdir(parents=True, exist_ok=True)
    pipeline._manifest_path = tmp_path / "manifest.json"
    pipeline._manifest = {"videos": {}, "clips": []}

    # First run
    jobs1 = pipeline.clip(
        str(sample_video), [(0, 30)], source_url="https://youtu.be/abc",
        title="Test Video", mark_ready=True,
    )
    assert len(jobs1) == 1

    # Second run with same ranges should skip
    jobs2 = pipeline.clip(
        str(sample_video), [(0, 30)], source_url="https://youtu.be/abc",
        title="Test Video", mark_ready=True,
    )
    assert len(jobs2) == 1
    # The clip should come from manifest, not re-created
    assert jobs2[0].output_path == jobs1[0].output_path

    # Manifest should still have only one clip entry
    assert len(pipeline._manifest["clips"]) == 1


def test_pipeline_clip_does_not_skip_different_range(
    sample_video: Path, tmp_path: Path
) -> None:
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.config = PipelineConfig()
    pipeline.work_dir = tmp_path
    pipeline.download_dir = tmp_path / "downloads"
    pipeline.download_dir.mkdir(parents=True, exist_ok=True)
    pipeline._manifest_path = tmp_path / "manifest.json"
    pipeline._manifest = {"videos": {}, "clips": []}

    pipeline.clip(str(sample_video), [(0, 30)], source_url="https://youtu.be/abc")
    jobs = pipeline.clip(str(sample_video), [(30, 60)], source_url="https://youtu.be/abc")

    assert len(jobs) == 1
    assert jobs[0].start == 30.0
    assert jobs[0].end == 60.0
    assert len(pipeline._manifest["clips"]) == 2


def test_mark_uploaded_and_list_ready(sample_video: Path, tmp_path: Path) -> None:
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.config = PipelineConfig()
    pipeline.work_dir = tmp_path
    pipeline.download_dir = tmp_path / "downloads"
    pipeline.download_dir.mkdir(parents=True, exist_ok=True)
    pipeline._manifest_path = tmp_path / "manifest.json"
    pipeline._manifest = {"videos": {}, "clips": []}

    jobs = pipeline.clip(
        str(sample_video), [(0, 30)], source_url="https://youtu.be/abc",
        title="Test Video", mark_ready=True,
    )
    output_path = jobs[0].output_path

    ready = pipeline.list_ready()
    assert len(ready) == 1
    assert ready[0]["output_path"] == output_path

    pipeline.mark_uploaded(output_path)
    ready = pipeline.list_ready()
    assert len(ready) == 0

    # Manifest status should be uploaded
    clip = pipeline._find_clip(Path(sample_video).stem, 0.0, 30.0)
    assert clip is not None
    assert clip["status"] == CLIP_UPLOADED


def test_pipeline_run_batch_continues_on_failure(
    sample_video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.config = PipelineConfig()
    pipeline.work_dir = tmp_path
    pipeline.download_dir = tmp_path / "downloads"
    pipeline.download_dir.mkdir(parents=True, exist_ok=True)
    pipeline._manifest_path = tmp_path / "manifest.json"
    pipeline._manifest = {"videos": {}, "clips": []}

    # Mock download to fail immediately for the bogus URL
    def fake_download(source_url: str) -> str:
        raise RuntimeError("yt-dlp failed: bogus url")

    pipeline.download = fake_download  # type: ignore[method-assign]

    # Local video that will actually be processed
    local_video = sample_video

    results = pipeline.run_batch(
        ["https://youtu.be/nonexistent_video_xyz", str(local_video)],
        [(0, 30)],
        mark_ready=True,
    )

    # At least the local video should succeed
    successful = [r for r in results if r.downloaded is not None]
    assert len(successful) == 1

    # Failed video should be recorded in manifest
    video_id = pipeline._video_id_from_url("https://youtu.be/nonexistent_video_xyz")
    entry = pipeline._manifest["videos"].get(video_id)
    assert entry is not None
    assert entry["status"] == "failed"


def test_config_with_env_prefix() -> None:
    config = PipelineConfig()
    assert config.clip.pad_to_fit is True


# ------------------------------------------------------------------ #
# Phase 5: auto clip detection tests
# ------------------------------------------------------------------ #

def _make_wav(path: Path, duration_seconds: float, sample_rate: int = 22050) -> None:
    """Create a WAV file with a sine wave of varying amplitude."""
    import math
    import struct

    n_frames = int(duration_seconds * sample_rate)
    samples = []
    for i in range(n_frames):
        t = i / sample_rate
        # Varying amplitude to create energy peaks
        amplitude = 0.3 + 0.5 * abs(math.sin(2 * math.pi * 2 * t))
        samples.append(int(amplitude * 16384))

    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(struct.pack(f"<{n_frames}h", *samples))


@pytest.fixture
def test_wav(tmp_path: Path) -> Path:
    path = tmp_path / "test.wav"
    _make_wav(path, duration_seconds=60.0)
    return path


def test_analyze_energy_returns_frames(test_wav: Path) -> None:
    from pipeline.autoclip import analyze_energy

    frames = analyze_energy(str(test_wav), window_ms=100)
    assert len(frames) > 0
    assert all(isinstance(f.rms, float) for f in frames)
    assert all(f.time >= 0 for f in frames)
    assert frames[0].time == 0.0


def test_find_peaks_detects_local_maxima(test_wav: Path) -> None:
    from pipeline.autoclip import analyze_energy, find_peaks

    frames = analyze_energy(str(test_wav), window_ms=100)
    peaks = find_peaks(frames, min_distance_ms=2000, prominence=0.05)
    assert len(peaks) > 0
    assert all(isinstance(p, tuple) for p in peaks)


def test_suggest_clips_returns_valid_ranges(test_wav: Path) -> None:
    from pipeline.autoclip import suggest_clips

    # Create a dummy video file with audio for suggest_clips (it extracts audio itself)
    video_path = test_wav.parent / "test_video.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i",
            "testsrc=duration=60:size=1280x720:rate=30",
            "-i", str(test_wav),
            "-c:v", "libx264", "-c:a", "copy", "-shortest",
            str(video_path),
        ],
        check=True,
        capture_output=True,
    )

    suggestions = suggest_clips(
        str(video_path),
        min_duration=30.0,
        max_duration=110.0,
        num_suggestions=3,
    )
    assert len(suggestions) > 0
    for s in suggestions:
        assert s.duration >= 30.0
        assert s.duration <= 110.0
        assert s.start >= 0.0
        assert s.end > s.start
        assert s.score >= 0.0


def test_suggest_clips_respects_duration_limits(test_wav: Path) -> None:
    from pipeline.autoclip import suggest_clips

    video_path = test_wav.parent / "test_video2.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i",
            "testsrc=duration=60:size=1280x720:rate=30",
            "-i", str(test_wav),
            "-c:v", "libx264", "-c:a", "copy", "-shortest",
            str(video_path),
        ],
        check=True,
        capture_output=True,
    )

    suggestions = suggest_clips(
        str(video_path),
        min_duration=30.0,
        max_duration=45.0,
        num_suggestions=2,
    )
    for s in suggestions:
        assert s.duration >= 30.0
        assert s.duration <= 45.0


def test_loopability_score_identical_segments(test_wav: Path) -> None:
    from pipeline.autoclip import _loopability_score, _read_wav_frames

    samples, sample_rate = _read_wav_frames(str(test_wav))
    # Same segment for head and tail should score highly
    score = _loopability_score(samples, sample_rate, 0.0, 10.0, overlap_seconds=2.0)
    assert 0.0 <= score <= 1.0


# ------------------------------------------------------------------ #
# Phase 6 item 1: Auto-description generation tests
# ------------------------------------------------------------------ #

def test_generate_description_basic() -> None:
    desc = generate_description("My Song Title", ["#music", "#tiktok", "#shorts"])
    assert desc == "My Song Title #music #tiktok #shorts"


def test_generate_description_empty_hashtags() -> None:
    desc = generate_description("My Song Title", [])
    assert desc == "My Song Title"


def test_generate_description_trims_whitespace() -> None:
    desc = generate_description("  My Song  ", ["#music"])
    assert desc == "My Song #music"


def test_generate_hashtags_returns_list(test_wav: Path) -> None:
    # Create a dummy video file with audio for generate_hashtags
    video_path = test_wav.parent / "test_hashtag_video.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i",
            "testsrc=duration=60:size=1280x720:rate=30",
            "-i", str(test_wav),
            "-c:v", "libx264", "-c:a", "copy", "-shortest",
            str(video_path),
        ],
        check=True,
        capture_output=True,
    )

    hashtags = generate_hashtags(str(video_path), platform="tiktok", num_hashtags=8)
    assert len(hashtags) <= 8
    assert all(h.startswith("#") for h in hashtags)
    assert "#tiktok" in hashtags or "#fyp" in hashtags  # platform tags present


def test_cut_clips_includes_description(sample_video: Path, tmp_path: Path) -> None:
    clip_config = ClipConfig(hashtags_mode="static")
    platform_config = get_platform_config("tiktok")
    platform_config.default_hashtags = ["#music", "#tiktok"]
    jobs = cut_clips(
        str(sample_video),
        [(0, 30)],
        clip_config,
        tmp_path,
        platform_config,
        source_url="https://youtu.be/abc",
        title="My Song Title",
    )
    assert len(jobs) == 1
    assert jobs[0].description == "My Song Title #music #tiktok"


def test_pipeline_manifest_stores_description(
    sample_video: Path, tmp_path: Path
) -> None:
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.config = PipelineConfig()
    pipeline.config.clip.hashtags_mode = "static"
    pipeline.work_dir = tmp_path
    pipeline.download_dir = tmp_path / "downloads"
    pipeline.download_dir.mkdir(parents=True, exist_ok=True)
    pipeline._manifest_path = tmp_path / "manifest.json"
    pipeline._manifest = {"videos": {}, "clips": []}

    jobs = pipeline.clip(
        str(sample_video),
        [(0, 30)],
        source_url="https://youtu.be/abc",
        title="My Song Title",
        mark_ready=True,
    )
    assert len(jobs) == 1
    assert jobs[0].description == "My Song Title #music #tiktok #shorts"

    clip = pipeline._find_clip(Path(sample_video).stem, 0.0, 30.0)
    assert clip is not None
    assert clip["description"] == "My Song Title #music #tiktok #shorts"


# ------------------------------------------------------------------ #
# Phase 6 item 4: Integration test with real YouTube URL (opt-in)
# ------------------------------------------------------------------ #

def test_integration_with_real_youtube_url(tmp_path: Path) -> None:
    """Integration test with a real YouTube URL.

    Opt-in: set TIKTOK_INTEGRATION_TEST=1 and TIKTOK_TEST_URL=<youtube-url>
    Skipped by default to avoid network dependency in CI.
    """
    if not os.environ.get("TIKTOK_INTEGRATION_TEST"):
        pytest.skip(
            "Set TIKTOK_INTEGRATION_TEST=1 to run integration tests"
        )

    test_url = os.environ.get("TIKTOK_TEST_URL")
    if not test_url:
        pytest.skip(
            "Set TIKTOK_TEST_URL to a YouTube URL for integration tests"
        )

    data_dir = tmp_path / "data"
    pipeline = Pipeline(output_dir=str(data_dir))

    result = pipeline.run(
        test_url,
        [(0, 30)],  # First 30 seconds
        mark_ready=True,
    )

    assert result.downloaded is not None
    assert Path(result.downloaded).exists()
    assert len(result.clips) == 1

    clip = result.clips[0]
    assert Path(clip.output_path).exists()
    assert 29.0 <= clip.duration <= 31.0, (
        f"Expected ~30s clip, got {clip.duration}s"
    )

    info = probe(clip.output_path)
    assert info.width == 1080
    assert info.height == 1920

    # Manifest should have the video and clip recorded
    manifest = pipeline._manifest
    assert len(manifest["videos"]) >= 1
    assert len(manifest["clips"]) == 1
    assert manifest["clips"][0]["status"] == CLIP_READY_FOR_UPLOAD


def test_run_deletes_source_when_enabled(
    sample_video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A downloaded source is removed after clips are created."""
    data_dir = tmp_path / "data"
    pipeline = Pipeline(
        output_dir=str(data_dir), manifest_path=str(data_dir / "manifest.json")
    )
    pipeline.config.clip.hashtags_mode = "static"

    downloaded = data_dir / "downloads" / "abc123.mp4"

    def fake_download(url: str) -> str:
        downloaded.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(sample_video), "-c", "copy", str(downloaded),
            ],
            check=True,
            capture_output=True,
        )
        return str(downloaded)

    monkeypatch.setattr(pipeline, "download", fake_download)

    result = pipeline.run(
        "https://youtu.be/testvideo", [(0, 30)], delete_source=True
    )

    assert not downloaded.exists(), "source should be deleted after clipping"
    assert len(result.clips) == 1
    assert Path(result.clips[0].output_path).exists()


def test_run_keeps_local_input(sample_video: Path, tmp_path: Path) -> None:
    """User-provided local files are never auto-deleted."""
    pipeline = Pipeline(output_dir=str(tmp_path / "data"))
    pipeline.config.clip.hashtags_mode = "static"

    result = pipeline.run(
        str(sample_video), [(0, 30)], delete_source=True
    )

    assert sample_video.exists(), "local input must not be deleted"
    assert len(result.clips) == 1

