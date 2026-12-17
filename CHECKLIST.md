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
- [x] `tests/test_pipeline.py` — 19 tests (probe, clipping dims/duration, short/long/inverted/out-of-range validation, config defaults, JSON config load, idempotency, status tracking, batch failure, autoclip, loopability)
- [x] Smoke test on local 120s source → clips 1080×1920, H.264/AAC, exact durations, manifest written
- [x] Smoke test with `--auto-ranges` → audio-based clip suggestions, TikTok upload page opened
- [x] `ruff check pipeline tests` — clean
- [x] `mypy pipeline` — clean
- [x] `pytest` — 19 passed

## Phase 4: Resume/idempotency & batch (complete)
- [x] `pipeline/orchestrator.py` — manifest status tracking: `downloaded` / `failed` for videos; `clipped` / `ready_for_upload` / `uploaded` for clips
- [x] Idempotency — skips already-downloaded videos and already-clipped ranges on re-run
- [x] `run_batch()` — processes multiple URLs, continues on individual failures, records failures in manifest
- [x] `--urls-file` CLI flag — batch from a text file of URLs
- [x] `--open-upload` CLI flag — opens `tiktok.com/upload` in browser for ready clips (manual post, zero ban risk)
- [x] `mark_uploaded(path)` / `list_ready()` — track upload status per clip

## Phase 5: Auto clip detection — audio-based (complete)
- [x] `pipeline/autoclip.py` — WAV extraction, RMS energy analysis (100ms windows), peak detection, window generation centered on peaks, scoring (70% energy + 30% loopability), deduplication
- [x] `--auto-ranges` CLI flag — auto-detects clip ranges from audio energy instead of manual `--ranges`
- [x] `--auto-num` CLI flag — number of auto-suggestions (default: 3)
- [x] Loopability scoring — prefers clips where end audio matches start (good for TikTok auto-loop)

## Phase 6: Remaining / future work
- [x] Captions / burned-in text overlay — replaced with auto-description generation (title + hashtags in manifest, printed to CLI)
- [x] TikTok upload / publishing step — implemented via `--open-upload` (manual post, zero ban risk)
- [x] CLI flag for output directory override (`--output-dir`)
- [x] Integration test with an actual YouTube URL (opt-in via `TIKTOK_INTEGRATION_TEST=1` + `TIKTOK_TEST_URL`)

## Phase 7: Release hygiene (complete; push blocked on GitHub auth)
- [x] `.gitignore` covers `.venv/`, `data/`, `__pycache__/`, `.env` (committed)
- [x] Review `git status` / `git diff` — only `.gitignore` untracked besides `.kilo/` (tool config, excluded)
- [x] No secrets or API keys committed
- [ ] `git push -u origin main` — blocked on GitHub authentication (PAT or SSH needed)
