from pydantic import BaseModel, Field


class Variant(BaseModel):
    label: str
    url: str
    width: int | None = None
    height: int | None = None
    size_bytes: int | None = None
    # Some platforms serve video and audio separately; bot muxes these with ffmpeg.
    audio_url: str | None = None
    requires_mux: bool = False


class MediaItem(BaseModel):
    index: int = 1
    kind: str = "video"  # video | gif | image | audio
    thumbnail: str | None = None
    duration_seconds: float | None = None
    variants: list[Variant] = Field(default_factory=list)


class ResolvedMedia(BaseModel):
    id: str
    author: str
    handle: str
    platform: str
    text: str = ""
    avatar_url: str | None = None
    items: list[MediaItem] = Field(default_factory=list)
