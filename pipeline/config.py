from pydantic import BaseModel, Field


class DownloadConfig(BaseModel):
    output_dir: str = "data/downloads"
    format: str = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    write_info_json: bool = True
    write_thumbnail: bool = False


class ClipConfig(BaseModel):
    min_duration: float = 30.0
    max_duration: float = 110.0  # 1:50
    width: int = 1080
    height: int = 1920  # 9:16 TikTok vertical
    crf: int = 23
    preset: str = "fast"
    audio_bitrate: str = "128k"
    pad_to_fit: bool = True  # letterbox/pillarbox instead of crop when enabled
    default_hashtags: list[str] = Field(default_factory=lambda: ["#music", "#tiktok", "#shorts"])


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
