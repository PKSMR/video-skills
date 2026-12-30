"""Renderer-independent adapter layer for Video Skills 2.0 (WP04).

Keep the canonical FilmProject independent of renderer implementation details.
Supports the two proven production backends:
  - RemotionAdapter (programmable React/TypeScript motion graphics & UI films)
  - FFmpegAssemblyAdapter (media-driven editing, VFR->CFR, trims, overlays, transitions)
"""

from .base import (
    RenderAdapter,
    RenderUnit,
    coalesce_dirty_render_units,
    half_open_to_remotion_inclusive,
    verify_rendered_video_artifact,
)
from .ffmpeg_assembly import FFmpegAssemblyAdapter
from .remotion import RemotionAdapter

__all__ = [
    "RenderAdapter",
    "RenderUnit",
    "RemotionAdapter",
    "FFmpegAssemblyAdapter",
    "coalesce_dirty_render_units",
    "half_open_to_remotion_inclusive",
    "verify_rendered_video_artifact",
]
