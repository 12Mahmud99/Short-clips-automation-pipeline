from pydantic import BaseModel, Field


class DownloadConfig(BaseModel):
    output_dir: str = "data/downloads"
    format: str = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    write_info_json: bool = True
    write_thumbnail: bool = False
    delete_source: bool = False  # delete source video after clips are cut


class PlatformConfig(BaseModel):
    name: str = "tiktok"
    width: int = 1080
    height: int = 1920  # 9:16 vertical
    min_duration: float = 30.0
    max_duration: float = 110.0  # 1:50 for TikTok
    default_hashtags: list[str] = Field(
        default_factory=lambda: ["#music", "#tiktok", "#shorts"]
    )
    upload_url: str = "https://www.tiktok.com/upload"
    pad_to_fit: bool = True  # letterbox/pillarbox instead of crop when enabled


# Platform presets
PLATFORM_PRESETS: dict[str, PlatformConfig] = {
    "tiktok": PlatformConfig(
        name="tiktok",
        width=1080,
        height=1920,
        min_duration=30.0,
        max_duration=110.0,
        default_hashtags=["#music", "#tiktok", "#shorts"],
        upload_url="https://www.tiktok.com/upload",
        pad_to_fit=True,
    ),
    "youtube_shorts": PlatformConfig(
        name="youtube_shorts",
        width=1080,
        height=1920,
        min_duration=30.0,
        max_duration=60.0,
        default_hashtags=["#shorts", "#youtube", "#music"],
        upload_url="https://www.youtube.com/upload",
        pad_to_fit=True,
    ),
    "instagram_reels": PlatformConfig(
        name="instagram_reels",
        width=1080,
        height=1920,
        min_duration=30.0,
        max_duration=90.0,
        default_hashtags=["#reels", "#instagram", "#music"],
        upload_url="https://www.instagram.com/reels",
        pad_to_fit=True,
    ),
}


def get_platform_config(name: str) -> PlatformConfig:
    """Return platform config by name, defaulting to tiktok."""
    base = PLATFORM_PRESETS.get(name, PLATFORM_PRESETS["tiktok"])
    return base.model_copy()


class ClipConfig(BaseModel):
    platform: str = "tiktok"
    crf: int = 23
    preset: str = "fast"
    audio_bitrate: str = "128k"
    pad_to_fit: bool = True  # letterbox/pillarbox instead of crop when enabled
    hashtags_mode: str = "hybrid"  # static, dynamic, or hybrid


class PipelineConfig(BaseModel):
    download: DownloadConfig = Field(default_factory=DownloadConfig)
    clip: ClipConfig = Field(default_factory=ClipConfig)
    work_dir: str = "data"
    manifest_path: str = "data/manifest.json"


def load_config(path: str | None = None) -> PipelineConfig:
    if path:
        import json

        with open(path) as f:
            raw = json.load(f)
        return PipelineConfig(**raw)
    return PipelineConfig()