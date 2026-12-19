"""End-to-end TikTok clip pipeline."""

from __future__ import annotations

import json
import logging
import shutil
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from .autoclip import suggest_clips
from .clipper import ClipJob, cut_clips
from .config import ClipConfig, PlatformConfig, get_platform_config, load_config

logger = logging.getLogger(__name__)

# Manifest status values
VIDEO_DOWNLOADED = "downloaded"
VIDEO_FAILED = "failed"

CLIP_CLIPPED = "clipped"
CLIP_READY_FOR_UPLOAD = "ready_for_upload"
CLIP_UPLOADED = "uploaded"
CLIP_FAILED = "failed"


@dataclass
class PipelineResult:
    downloaded: str | None
    clips: list[ClipJob]


class Pipeline:
    def __init__(
        self,
        config_path: str | None = None,
        output_dir: str | None = None,
        platform: str = "tiktok",
        manifest_path: str | None = None,
    ) -> None:
        self.config = load_config(config_path)
        if output_dir:
            self.config.download.output_dir = output_dir
            self.config.work_dir = output_dir
        if manifest_path:
            self.config.manifest_path = manifest_path
        self.config.clip.platform = platform
        self.platform_config = get_platform_config(platform)
        self.work_dir = Path(self.config.work_dir)
        self.download_dir = Path(self.config.download.output_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._ffprobe = shutil.which("ffprobe")
        self._ffmpeg = shutil.which("ffmpeg")
        if not self._ffprobe or not self._ffmpeg:
            raise RuntimeError("ffmpeg and ffprobe must be installed and on PATH")
        self._manifest_path = Path(self.config.manifest_path)
        self._manifest = self._load_manifest()

    # ------------------------------------------------------------------ #
    # Manifest persistence
    # ------------------------------------------------------------------ #
    def _load_manifest(self) -> dict:
        if self._manifest_path.exists():
            try:
                data = json.loads(self._manifest_path.read_text())
                data.setdefault("videos", {})
                data.setdefault("clips", [])
                return data
            except json.JSONDecodeError:
                logger.warning("Manifest corrupted, starting fresh")
        return {"videos": {}, "clips": []}

    def _save_manifest(self) -> None:
        self._manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self._manifest_path.write_text(json.dumps(self._manifest, indent=2))

    # ------------------------------------------------------------------ #
    # Idempotency checks
    # ------------------------------------------------------------------ #
    def _video_id_from_path(self, video_path: str) -> str:
        return Path(video_path).stem

    def _video_already_downloaded(self, video_id: str) -> bool:
        entry = self._manifest.get("videos", {}).get(video_id)
        if not entry or entry.get("status") != VIDEO_DOWNLOADED:
            return False
        return Path(entry.get("local_path", "")).exists()

    def _clip_already_done(
        self, video_id: str, start: float, end: float
    ) -> bool:
        for clip in self._manifest.get("clips", []):
            if (
                clip.get("video_id") == video_id
                and clip.get("start") == start
                and clip.get("end") == end
                and clip.get("status")
                in (CLIP_CLIPPED, CLIP_READY_FOR_UPLOAD, CLIP_UPLOADED)
                and Path(clip.get("output_path", "")).exists()
            ):
                return True
        return False

    def _find_clip(self, video_id: str, start: float, end: float) -> dict | None:
        for clip in self._manifest.get("clips", []):
            if (
                clip.get("video_id") == video_id
                and clip.get("start") == start
                and clip.get("end") == end
            ):
                return clip
        return None

    def _clip_status(
        self, video_id: str, start: float, end: float
    ) -> str | None:
        clip = self._find_clip(video_id, start, end)
        return clip.get("status") if clip else None

    # ------------------------------------------------------------------ #
    # Manifest updates
    # ------------------------------------------------------------------ #
    def _record_video(
        self,
        video_id: str,
        source_url: str,
        local_path: str,
        status: str = VIDEO_DOWNLOADED,
        title: str = "",
        platform: str = "tiktok",
    ) -> None:
        self._manifest.setdefault("videos", {})[video_id] = {
            "source_url": source_url,
            "local_path": local_path,
            "status": status,
            "title": title,
            "platform": platform,
        }

    def _record_clip(
        self,
        video_id: str,
        title: str,
        source_url: str,
        start: float,
        end: float,
        duration: float,
        output_path: str,
        status: str = CLIP_CLIPPED,
        description: str = "",
        platform: str = "tiktok",
    ) -> None:
        # Remove any existing entry for this exact clip
        self._manifest["clips"] = [
            c
            for c in self._manifest.get("clips", [])
            if not (
                c.get("video_id") == video_id
                and c.get("start") == start
                and c.get("end") == end
            )
        ]
        self._manifest["clips"].append(
            {
                "video_id": video_id,
                "title": title,
                "source_url": source_url,
                "start": start,
                "end": end,
                "duration": duration,
                "output_path": output_path,
                "status": status,
                "description": description,
                "platform": platform,
            }
        )

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def run(
        self,
        source_url: str,
        clip_ranges: list[tuple[float, float]] | None = None,
        mark_ready: bool = True,
        open_upload: bool = False,
        auto_ranges: bool = False,
        auto_num: int = 3,
        delete_source: bool | None = None,
    ) -> PipelineResult:
        """Download a YouTube video and cut it into platform-ready clips."""
        platform_config = getattr(
            self, "platform_config", get_platform_config("tiktok")
        )
        platform = platform_config.name
        delete_source = (
            self.config.download.delete_source
            if delete_source is None
            else delete_source
        )
        local_input = Path(source_url).exists()
        if local_input:
            video_id = self._video_id_from_path(source_url)
            local_path = str(Path(source_url).resolve())
            downloaded = local_path
            self._record_video(
                video_id=video_id,
                source_url=local_path,
                local_path=local_path,
                status=VIDEO_DOWNLOADED,
                title=Path(source_url).stem,
                platform=platform,
            )
            self._save_manifest()
            logger.info("Using local file: %s", downloaded)
        else:
            video_id = self._video_id_from_url(source_url)
            if self._video_already_downloaded(video_id):
                entry = self._manifest["videos"][video_id]
                downloaded = entry["local_path"]
                logger.info(
                    "Skipping download (already in manifest): %s", downloaded
                )
            else:
                downloaded = self.download(source_url)
                video_id = self._video_id_from_path(downloaded)
                # Try to get title from yt-dlp info json if present
                title = self._extract_title(downloaded)
                self._record_video(
                    video_id=video_id,
                    source_url=source_url,
                    local_path=downloaded,
                    status=VIDEO_DOWNLOADED,
                    title=title,
                    platform=platform,
                )
                self._save_manifest()
                logger.info("Downloaded to %s", downloaded)

        # Auto-detect ranges from audio energy if requested
        if auto_ranges:
            if clip_ranges is None:
                clip_ranges = []
            detected = suggest_clips(
                downloaded,
                min_duration=self.platform_config.min_duration,
                max_duration=self.platform_config.max_duration,
                num_suggestions=auto_num,
            )
            for s in detected:
                clip_ranges.append((s.start, s.end))
            logger.info(
                "Auto-detected %d clip range(s): %s",
                len(detected),
                [(s.start, s.end) for s in detected],
            )

        if not clip_ranges:
            raise ValueError(
                "No clip ranges provided. Use --ranges or --auto-ranges."
            )

        existing_clip_count = sum(
            1
            for c in self._manifest.get("clips", [])
            if c.get("video_id") == video_id
        )
        clip_status = CLIP_READY_FOR_UPLOAD if mark_ready else CLIP_CLIPPED
        clips = self.clip(
            downloaded,
            clip_ranges,
            clip_config=self.config.clip,
            platform_config=platform_config,
            source_url=source_url,
            title=self._manifest.get("videos", {})
            .get(video_id, {})
            .get("title", ""),
            mark_ready=mark_ready,
            clip_status=clip_status,
        )
        new_clip_count = sum(
            1
            for c in self._manifest.get("clips", [])
            if c.get("video_id") == video_id
        )

        if (
            delete_source
            and not local_input
            and new_clip_count > existing_clip_count
        ):
            self._delete_source(downloaded)

        if open_upload:
            self._open_upload_for_ready_clips()

        return PipelineResult(downloaded=downloaded, clips=clips)

    def _delete_source(self, path: str) -> None:
        """Delete a downloaded source file, keeping only generated clips."""
        source = Path(path)
        if not source.exists():
            logger.info("Source already absent: %s", source)
            return
        source.unlink()
        logger.info("Deleted source video, keeping clips only: %s", source)

    def run_batch(
        self,
        urls: list[str],
        clip_ranges: list[tuple[float, float]] | None = None,
        mark_ready: bool = True,
        open_upload: bool = False,
        auto_ranges: bool = False,
        auto_num: int = 3,
        delete_source: bool | None = None,
    ) -> list[PipelineResult]:
        """Process multiple URLs in sequence, continuing on individual failures."""
        results: list[PipelineResult] = []
        for url in urls:
            try:
                result = self.run(
                    url,
                    clip_ranges,
                    mark_ready=mark_ready,
                    open_upload=False,
                    auto_ranges=auto_ranges,
                    auto_num=auto_num,
                    delete_source=delete_source,
                )
                results.append(result)
            except Exception as exc:  # noqa: BLE001
                logger.error("Failed to process %s: %s", url, exc)
                video_id = self._video_id_from_url(url)
                self._record_video(
                    video_id=video_id,
                    source_url=url,
                    local_path="",
                    status=VIDEO_FAILED,
                    platform=getattr(
                        self, "platform_config", get_platform_config("tiktok")
                    ).name,
                )
                self._save_manifest()

        if open_upload:
            self._open_upload_for_ready_clips()

        return results

    def download(self, source_url: str) -> str:
        from .downloader import download_video

        return download_video(source_url, self.download_dir, self.config.download)

    def clip(
        self,
        video_path: str,
        clip_ranges: list[tuple[float, float]],
        clip_config: ClipConfig | None = None,
        platform_config: PlatformConfig | None = None,
        source_url: str = "",
        title: str = "",
        mark_ready: bool = True,
        clip_status: str | None = None,
    ) -> list[ClipJob]:
        """Cut `video_path` into clips, skipping any already in the manifest."""
        if clip_config is None:
            clip_config = self.config.clip
        if platform_config is None:
            platform_config = getattr(
                self, "platform_config", get_platform_config("tiktok")
            )
        video_id = self._video_id_from_path(video_path)
        platform = platform_config.name
        if not title:
            title = Path(video_path).stem
        if clip_status is None:
            clip_status = CLIP_READY_FOR_UPLOAD if mark_ready else CLIP_CLIPPED

        # Filter out already-done clips (idempotency)
        new_ranges: list[tuple[float, float]] = []
        existing_jobs: list[ClipJob] = []

        for start, end in clip_ranges:
            if self._clip_already_done(video_id, start, end):
                existing = self._find_clip(video_id, start, end)
                if existing:
                    existing_jobs.append(
                        ClipJob(
                            source_url=existing.get("source_url", ""),
                            video_id=existing["video_id"],
                            title=existing["title"],
                            start=existing["start"],
                            end=existing["end"],
                            duration=existing["duration"],
                            output_path=existing["output_path"],
                            platform=existing.get("platform", platform),
                            description=existing.get("description", ""),
                        )
                    )
                    logger.info(
                        "Skipping clip (already in manifest): %s %.1f-%.1f",
                        video_id,
                        start,
                        end,
                    )
                continue
            new_ranges.append((start, end))

        if not new_ranges:
            self._save_manifest()
            return existing_jobs

        new_jobs = cut_clips(
            video_path,
            new_ranges,
            clip_config,
            self.work_dir,
            platform_config,
            source_url=source_url,
            title=title,
        )

        for job in new_jobs:
            self._record_clip(
                video_id=job.video_id,
                title=job.title,
                source_url=job.source_url or source_url,
                start=job.start,
                end=job.end,
                duration=job.duration,
                output_path=job.output_path,
                status=clip_status,
                description=job.description,
                platform=platform,
            )

        self._save_manifest()
        return existing_jobs + new_jobs

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _video_id_from_url(self, url: str) -> str:
        # Best-effort: yt-dlp names files by YouTube ID, so we derive a stable id.
        # For non-YouTube URLs we fall back to a sanitized hash of the URL.
        import hashlib

        return hashlib.sha1(url.encode()).hexdigest()[:16]

    def _extract_title(self, local_path: str) -> str:
        info_path = Path(local_path).with_suffix(".info.json")
        if info_path.exists():
            try:
                data = json.loads(info_path.read_text())
                return str(data.get("title", Path(local_path).stem))
            except (json.JSONDecodeError, OSError):
                pass
        return Path(local_path).stem

    def _open_upload_for_ready_clips(self) -> None:
        """Open upload page for ready clips based on platform."""
        ready = [
            c
            for c in self._manifest.get("clips", [])
            if c.get("status") == CLIP_READY_FOR_UPLOAD
            and Path(c.get("output_path", "")).exists()
        ]
        if not ready:
            logger.info("No ready_for_upload clips to open")
            return
        platform_config = getattr(
            self, "platform_config", get_platform_config("tiktok")
        )
        upload_url = platform_config.upload_url
        logger.info(
            "Opening %s upload page (%d clip(s) ready)",
            platform_config.name,
            len(ready),
        )
        webbrowser.open(upload_url)

    def mark_uploaded(self, output_path: str) -> None:
        """Mark a clip as uploaded in the manifest."""
        for clip in self._manifest.get("clips", []):
            if clip.get("output_path") == output_path:
                clip["status"] = CLIP_UPLOADED
        self._save_manifest()
        logger.info("Marked %s as uploaded", output_path)

    def list_ready(self) -> list[dict]:
        """Return clips that are ready_for_upload."""
        return [
            c
            for c in self._manifest.get("clips", [])
            if c.get("status") == CLIP_READY_FOR_UPLOAD
            and Path(c.get("output_path", "")).exists()
        ]


def default_cli() -> int:
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="TikTok clip automation pipeline")
    parser.add_argument(
        "urls",
        nargs="*",
        help="YouTube video URL or local file path (can specify multiple)",
    )
    parser.add_argument(
        "--urls-file",
        help="File with one URL per line",
    )
    parser.add_argument(
        "--ranges",
        help="Clip ranges as 'start:end,start:end' (seconds)",
    )
    parser.add_argument(
        "--auto-ranges",
        action="store_true",
        help="Auto-detect clip ranges from audio energy (drops/choruses)",
    )
    parser.add_argument(
        "--auto-num",
        type=int,
        default=3,
        help="Number of auto-detected clip suggestions (default: 3)",
    )
    parser.add_argument(
        "--config",
        help="JSON config path",
    )
    parser.add_argument(
        "--output-dir",
        help="Override output directory for downloads and clips",
    )
    parser.add_argument(
        "--platform",
        choices=["tiktok", "youtube_shorts", "instagram_reels"],
        default="tiktok",
        help="Target social platform (default: tiktok)",
    )
    parser.add_argument(
        "--hashtags-mode",
        choices=["static", "dynamic", "hybrid"],
        default="hybrid",
        help="Hashtag generation mode: static (platform defaults), dynamic (audio analysis), hybrid (both)",
    )
    parser.add_argument(
        "--open-upload",
        action="store_true",
        help="Open platform upload page in browser after processing",
    )
    parser.add_argument(
        "--no-ready",
        action="store_true",
        help="Mark clips as 'clipped' instead of 'ready_for_upload'",
    )
    parser.add_argument(
        "--delete-source",
        action="store_true",
        default=None,
        help="Delete the downloaded source video after clipping (keeps only clips)",
    )
    args = parser.parse_args()

    # Collect URLs from positional args and optional file
    urls: list[str] = list(args.urls)
    if args.urls_file:
        urls_file = Path(args.urls_file)
        if not urls_file.exists():
            logger.error("URLs file not found: %s", urls_file)
            return 1
        urls.extend(
            line.strip()
            for line in urls_file.read_text().splitlines()
            if line.strip()
        )

    if not urls:
        logger.error("No URLs provided. Use positional args or --urls-file")
        return 1

    ranges: list[tuple[float, float]] | None = None
    if args.ranges:
        ranges = []
        for item in args.ranges.split(","):
            start, end = item.split(":")
            ranges.append((float(start), float(end)))

    if not args.auto_ranges and ranges is None:
        logger.error(
            "No clip ranges provided. Use --ranges or --auto-ranges."
        )
        return 1

    pipeline = Pipeline(
        args.config, output_dir=args.output_dir, platform=args.platform
    )
    pipeline.config.clip.hashtags_mode = args.hashtags_mode
    mark_ready = not args.no_ready

    run_kwargs = {
        "mark_ready": mark_ready,
        "open_upload": args.open_upload,
        "auto_ranges": args.auto_ranges,
        "auto_num": args.auto_num,
        "delete_source": args.delete_source,
    }

    if len(urls) == 1:
        result = pipeline.run(urls[0], ranges, **run_kwargs)
        results = [result]
    else:
        results = pipeline.run_batch(urls, ranges, **run_kwargs)

    pipeline_platform = getattr(
        pipeline, "platform_config", get_platform_config("tiktok")
    )
    print(f"Platform: {pipeline_platform.name}")
    print(f"Output dir: {pipeline.download_dir}")
    for result in results:
        print(f"Downloaded: {result.downloaded}")
        for c in result.clips:
            print(
                f"Clip: {c.output_path} ({c.start}s-{c.end}s, {c.duration:.1f}s)"
            )
            if c.description:
                print(f"  Caption: {c.description}")

    ready = pipeline.list_ready()
    if ready:
        print(f"\n{len(ready)} clip(s) ready for upload in manifest")

    return 0


if __name__ == "__main__":
    raise SystemExit(default_cli())
