import json
import subprocess
from pathlib import Path

import pytest

from pipeline.clipper import ClipJob, cut_clips, probe
from pipeline.config import ClipConfig, DownloadConfig, PipelineConfig, load_config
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
    assert config.clip.min_duration == 30.0
    assert config.clip.max_duration == 110.0
    assert config.clip.width == 1080
    assert config.clip.height == 1920


def test_load_config_from_json(tmp_path: Path) -> None:
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps({"clip": {"min_duration": 45, "crf": 20}}))
    config = load_config(str(cfg_path))
    assert config.clip.min_duration == 45.0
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

