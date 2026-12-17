# TikTok Clip Automation Pipeline — Project Checklist

## Phase 1: Project scaffolding
- [x] Repository structure inspected (`AGENTS.md`, empty `client/`/`mobile/`/`server/` notes)
- [x] Available tooling verified (ffmpeg, ffprobe, python3 3.12, node/npm)
- [x] Python virtual environment created (`.venv`)
- [x] `requirements.txt` defined (yt-dlp, pydantic, pytest)
- [x] `.env.example` created with `TIKTOK_*` env vars
- [x] `pyproject.toml` configured (pytest paths)

## Phase 2: Core pipeline implementation
- [x] `pipeline/config.py` — Pydantic settings (clip 30s–110s, 1080×1920, CRF/preset/bitrate, JSON/env loading)
- [x] `pipeline/downloader.py` — yt-dlp wrapper (invoked via `python -m yt_dlp`), local-file passthrough
- [x] `pipeline/clipper.py` — ffmpeg clip extraction, vertical 9:16, duration validation (30s–110s), pad-to-fit / crop modes
- [x] `pipeline/orchestrator.py` — `Pipeline.run(url, ranges)`, manifest writing (`data/manifest.json`)
- [x] `pipeline/cli.py` + `pipeline/__main__.py` — entry point (`python -m pipeline <url> --ranges ...`)
- [x] `pipeline/__init__.py` — public exports

## Phase 3: Quality & verification
- [x] `tests/test_pipeline.py` — 8 tests (probe, clipping dims/duration, short/long/inverted/out-of-range validation, config defaults, JSON config load)
- [x] Smoke test on local 120s source → clips 1080×1920, H.264/AAC, exact durations, manifest written
- [x] `ruff check pipeline tests` — clean
- [x] `mypy pipeline` — clean
- [x] `pytest` — 8 passed

## Phase 4: Remaining / future work
- [ ] Auto clip detection (scene/silence-based range suggestion)
- [ ] Captions / burned-in text overlay
- [ ] TikTok upload / publishing step
- [ ] Batch processing (multiple YouTube URLs from a playlist/file)
- [ ] Resume / idempotency (skip already-downloaded videos)
- [ ] CLI flag for output directory override
- [ ] Integration test with an actual YouTube URL (network-dependent)

## Phase 5: Release hygiene (before committing)
- [ ] `.gitignore` covers `.venv/`, `data/`, `__pycache__/`, `.env`
- [ ] Review `git status` / `git diff` for intended files only
- [ ] No secrets or API keys committed
