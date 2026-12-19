# TikTok Clip Automation Pipeline — Project Checklist

## Phase 1: Project scaffolding
- [x] Repository structure inspected (`AGENTS.md`, empty `client/`/`mobile/`/`server/` notes)
- [x] Available tooling verified (ffmpeg, ffprobe, python3 3.12, node/npm)
- [x] Python virtual environment created (`.venv`)
- [x] `requirements.txt` defined (yt-dlp, pydantic, pytest)
- [x] `.env.example` created with `TIKTOK_*` env vars
- [x] `pyproject.toml` configured (pytest paths)

## Phase 2: Core pipeline implementation
- [x] `pipeline/config.py` — Pydantic settings (PlatformConfig presets, ClipConfig, DownloadConfig)
- [x] `pipeline/downloader.py` — yt-dlp wrapper (invoked via `python -m yt_dlp`), local-file passthrough
- [x] `pipeline/clipper.py` — ffmpeg clip extraction, platform-aware dimensions/duration, pad-to-fit / crop modes
- [x] `pipeline/autoclip.py` — audio energy-based auto clip detection
- [x] `pipeline/orchestrator.py` — `Pipeline.run(url, ranges)`, manifest writing (`data/manifest.json`)
- [x] `pipeline/cli.py` + `pipeline/__main__.py` — entry point (`python -m pipeline <url> --ranges ...`)
- [x] `pipeline/__init__.py` — public exports

## Phase 3: Quality & verification
- [x] `tests/test_pipeline.py` — 25 tests (probe, clipping dims/duration, short/long/inverted/out-of-range validation, config defaults, JSON config load, idempotency, status tracking, batch failure, autoclip, loopability, auto-descriptions, multi-platform, dynamic hashtags)
- [x] Smoke test on local 120s source → clips 1080×1920, H.264/AAC, exact durations, manifest written
- [x] Smoke test with `--auto-ranges` → audio-based clip suggestions, TikTok upload page opened
- [x] Smoke test with `--platform youtube_shorts` → different duration/hashtags/upload URL
- [x] Smoke test with `--hashtags-mode dynamic` → audio-analyzed hashtags per clip
- [x] `ruff check pipeline tests` — clean
- [x] `mypy pipeline` — clean
- [x] `pytest` — 25 passed

## Phase 4: Resume/idempotency & batch (complete)
- [x] `pipeline/orchestrator.py` — manifest status tracking: `downloaded` / `failed` for videos; `clipped` / `ready_for_upload` / `uploaded` for clips
- [x] Idempotency — skips already-downloaded videos and already-clipped ranges on re-run
- [x] `run_batch()` — processes multiple URLs, continues on individual failures, records failures in manifest
- [x] `--urls-file` CLI flag — batch from a text file of URLs
- [x] `--open-upload` CLI flag — opens platform upload page in browser for ready clips (manual post, zero ban risk)
- [x] `mark_uploaded(path)` / `list_ready()` — track upload status per clip

## Phase 5: Auto clip detection — audio-based (complete)
- [x] `pipeline/autoclip.py` — WAV extraction, RMS energy analysis (100ms windows), peak detection, window generation centered on peaks, scoring (70% energy + 30% loopability), deduplication
- [x] `--auto-ranges` CLI flag — auto-detects clip ranges from audio energy instead of manual `--ranges`
- [x] `--auto-num` CLI flag — number of auto-suggestions (default: 3)
- [x] Loopability scoring — prefers clips where end audio matches start (good for TikTok auto-loop)

## Phase 6: Multi-platform support (complete)
- [x] `pipeline/config.py` — `PlatformConfig` with per-platform presets: tiktok (30s-110s, #music #tiktok #shorts, tiktok.com/upload), youtube_shorts (30s-60s, #shorts #youtube #music, youtube.com/upload), instagram_reels (30s-90s, #reels #instagram #music, instagram.com/reels)
- [x] `--platform` CLI flag (choices: tiktok, youtube_shorts, instagram_reels; default: tiktok)
- [x] Platform-aware clip dimensions, duration validation, descriptions, and upload URLs
- [x] Platform stored in manifest for videos and clips
- [x] `--open-upload` opens the correct platform's upload page

## Phase 6b: Auto descriptions + dynamic hashtags (complete)
- [x] `pipeline/clipper.py` — `generate_description()` and `_generate_clip_description()` using platform/audio hashtags
- [x] `pipeline/hashtag_generator.py` — tempo/energy/brightness audio analysis → genre/mood hashtags
- [x] `ClipConfig.hashtags_mode` — static (platform defaults), dynamic (audio analysis), hybrid (both)
- [x] `--hashtags-mode` CLI flag (choices: static, dynamic, hybrid; default: hybrid)
- [x] Descriptions stored in manifest and printed to CLI under `Caption:`
- [x] Each clip gets unique hashtags based on its audio content

## Phase 8: Source cleanup (complete)
- [x] `pipeline/config.py` — `DownloadConfig.delete_source` (default `False`)
- [x] `pipeline/orchestrator.py` — `--delete-source` CLI flag; deletes downloaded source only after new clips are created; never deletes user-provided local inputs; skips deletion when all clips already existed (idempotent)
- [x] `tests/test_pipeline.py` — source deleted when enabled; local input preserved; manifests isolated per test
- [x] `ruff`, `mypy`, full suite `27 passed, 1 skipped`

## Phase 7: Release hygiene (complete; push blocked on GitHub auth)
- [x] `.gitignore` covers `.venv/`, `data/`, `__pycache__/`, `.env` (committed)
- [x] Review `git status` / `git diff` — only `.gitignore` untracked besides `.kilo/` (tool config, excluded)
- [x] No secrets or API keys committed
- [ ] `git push -u origin main` — blocked on GitHub authentication (PAT or SSH needed)
