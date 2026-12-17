# Short-clips-automation-pipeline

Automation pipeline that takes YouTube videos and cuts them into TikTok-ready vertical clips (30s–1:50, 1080×1920).

## Stack

- Python 3.12 + ffmpeg / ffprobe
- yt-dlp (YouTube downloading)
- pydantic (configuration)
- pytest (testing)

## Usage

```bash
# Create and activate the virtual environment
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Cut a YouTube video or local file into TikTok clips
python -m pipeline https://youtu.be/VIDEO_ID --ranges 0:45,60:105

# Or use a local file directly
python -m pipeline data/source.mp4 --ranges 0:30,30:75
```

Ranges are `start:end` in seconds, comma-separated. Each clip is validated to be 30s–110s and encoded as H.264/AAC in 1080×1920 (9:16 vertical). A `data/manifest.json` is written listing every clip.

## Project structure

```
pipeline/          # Core pipeline package
  config.py        # Pydantic settings (durations, resolution, bitrate)
  downloader.py    # yt-dlp download wrapper
  clipper.py       # ffmpeg vertical clip extraction
  orchestrator.py  # End-to-end run + manifest
  cli.py           # CLI entry point
tests/             # pytest suite
.data/             # Downloads, clips, and manifest (runtime output)
requirements.txt   # Python dependencies
.env.example       # Environment variable template
```

## Verification

```bash
pytest              # run test suite
ruff check pipeline tests   # lint
mypy pipeline       # type check
```
