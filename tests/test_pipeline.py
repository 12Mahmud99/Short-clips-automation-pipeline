import json
import subprocess
from pathlib import Path

import pytest

from pipeline.clipper import ClipJob, cut_clips, probe
from pipeline.config import ClipConfig, DownloadConfig, PipelineConfig, load_config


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
