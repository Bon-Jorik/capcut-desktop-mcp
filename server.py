"""CapCut 10.1-native MCP server for Antigravity (stdio transport).

Exposes 24 tools covering project management, media probing, audio beat
analysis, timeline editing, keyframes/Ken Burns, fades, transitions,
native CapCut cloud filters (468+), transitions (116+), animations (174+),
video effects (440+), color adjustments, and atomic batch assembly.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

# Ensure sibling modules are importable regardless of working directory.
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# Never log to stdout — stdio MCP transport owns stdout exclusively.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="[capcut-mcp] %(levelname)s: %(message)s",
)

from mcp.server.fastmcp import FastMCP  # noqa: E402

from capcut_engine import CapCutEngine  # noqa: E402
from media_probe import (  # noqa: E402
    analyze_audio_beats as _analyze_audio_beats,
    probe_directory as _probe_directory,
    probe_media as _probe_media,
)

mcp = FastMCP("capcut")
engine = CapCutEngine()


@mcp.tool()
def list_projects() -> dict[str, Any]:
    """List all CapCut Desktop projects registered in root_meta_info.json."""
    return engine.list_projects()


@mcp.tool()
def inspect_project(project: str) -> dict[str, Any]:
    """Inspect a CapCut project (by name, draft_id, or folder path)."""
    return engine.inspect_project(project)


@mcp.tool()
def create_project(
    name: str,
    width: int = 1920,
    height: int = 1080,
    fps: float = 30.0,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create a new CapCut 10.1 multi-timeline draft and register it in CapCut."""
    return engine.create_project(name=name, width=width, height=height, fps=fps, overwrite=overwrite)


@mcp.tool()
def duplicate_project(
    source_project: str,
    new_name: str,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Duplicate an existing CapCut project under a new name."""
    return engine.duplicate_project(source_project=source_project, new_name=new_name, overwrite=overwrite)


@mcp.tool()
def configure_canvas(
    project: str,
    width: int,
    height: int,
    fps: float | None = None,
    ratio: str = "original",
) -> dict[str, Any]:
    """Update canvas resolution, aspect ratio label, and optional FPS."""
    return engine.configure_canvas(project=project, width=width, height=height, fps=fps, ratio=ratio)


@mcp.tool()
def clear_project_timeline(project: str) -> dict[str, Any]:
    """Clear all tracks and materials from a project timeline (creates backup first)."""
    return engine.clear_project_timeline(project)


@mcp.tool()
def probe_media(path: str) -> dict[str, Any]:
    """Probe a single photo, video, or audio file for dimensions, orientation, duration, and audio."""
    return _probe_media(path)


@mcp.tool()
def probe_directory(dir_path: str, recursive: bool = False) -> dict[str, Any]:
    """Scan a directory and probe all supported photo, video, and audio files."""
    return _probe_directory(dir_path=dir_path, recursive=recursive)


@mcp.tool()
def analyze_audio_beats(audio_path: str, hop_sec: float = 0.02) -> dict[str, Any]:
    """Estimate BPM, beat timestamps, 2s energy profile, and section boundaries of an audio file."""
    return _analyze_audio_beats(audio_path=audio_path, hop_sec=hop_sec)


@mcp.tool()
def add_media_clip(
    project: str,
    file_path: str,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    source_start_sec: float = 0.0,
    track_index: int | None = None,
    fill_mode: str = "fit",
    blur_background: bool = False,
    blur_amount: float = 0.625,
    speed: float = 1.0,
    volume: float = 1.0,
    scale: float = 1.0,
    pos_x: float = 0.0,
    pos_y: float = 0.0,
    rotation: float = 0.0,
) -> dict[str, Any]:
    """Add a photo or video clip to a CapCut project timeline."""
    return engine.add_media_clip(
        project=project,
        file_path=file_path,
        start_sec=start_sec,
        duration_sec=duration_sec,
        source_start_sec=source_start_sec,
        track_index=track_index,
        fill_mode=fill_mode,
        blur_background=blur_background,
        blur_amount=blur_amount,
        speed=speed,
        volume=volume,
        scale=scale,
        pos_x=pos_x,
        pos_y=pos_y,
        rotation=rotation,
    )


@mcp.tool()
def add_audio_clip(
    project: str,
    file_path: str,
    start_sec: float = 0.0,
    duration_sec: float | None = None,
    source_start_sec: float = 0.0,
    track_index: int | None = None,
    volume: float = 1.0,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
    speed: float = 1.0,
) -> dict[str, Any]:
    """Add an audio clip with optional fade-in/fade-out to a CapCut project timeline."""
    return engine.add_audio_clip(
        project=project,
        file_path=file_path,
        start_sec=start_sec,
        duration_sec=duration_sec,
        source_start_sec=source_start_sec,
        track_index=track_index,
        volume=volume,
        fade_in_sec=fade_in_sec,
        fade_out_sec=fade_out_sec,
        speed=speed,
    )


@mcp.tool()
def add_text_overlay(
    project: str,
    text: str,
    start_sec: float = 0.0,
    duration_sec: float = 3.0,
    track_index: int | None = None,
    font_size: float = 8.0,
    color_hex: str = "#FFFFFF",
    stroke_color_hex: str | None = "#000000",
    stroke_width: float = 0.08,
    pos_x: float = 0.0,
    pos_y: float = 0.0,
    bold: bool = False,
    italic: bool = False,
    alignment: int = 1,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
    font_path: str | None = None,
) -> dict[str, Any]:
    """Add a text overlay (supports Cyrillic via CapCut's bundled NotoSans font)."""
    return engine.add_text_overlay(
        project=project,
        text=text,
        start_sec=start_sec,
        duration_sec=duration_sec,
        track_index=track_index,
        font_size=font_size,
        color_hex=color_hex,
        stroke_color_hex=stroke_color_hex,
        stroke_width=stroke_width,
        pos_x=pos_x,
        pos_y=pos_y,
        bold=bold,
        italic=italic,
        alignment=alignment,
        fade_in_sec=fade_in_sec,
        fade_out_sec=fade_out_sec,
        font_path=font_path,
    )


@mcp.tool()
def add_keyframes(
    project: str,
    segment_id: str,
    property_type: str,
    points: list[dict[str, float]],
) -> dict[str, Any]:
    """Set sorted keyframes on a segment. property_type: scale, scale_x, scale_y, pos_x, pos_y, rotation, alpha, volume."""
    return engine.add_keyframes(
        project=project,
        segment_id=segment_id,
        property_type=property_type,
        points=points,
    )


@mcp.tool()
def add_ken_burns(
    project: str,
    segment_id: str,
    start_scale: float = 1.0,
    end_scale: float = 1.12,
    start_x: float = 0.0,
    end_x: float = 0.0,
    start_y: float = 0.0,
    end_y: float = 0.0,
) -> dict[str, Any]:
    """Apply a smooth Ken Burns zoom/pan animation across a segment's duration."""
    return engine.add_ken_burns(
        project=project,
        segment_id=segment_id,
        start_scale=start_scale,
        end_scale=end_scale,
        start_x=start_x,
        end_x=end_x,
        start_y=start_y,
        end_y=end_y,
    )


@mcp.tool()
def add_fade(
    project: str,
    segment_id: str,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
) -> dict[str, Any]:
    """Apply offline-safe alpha fade-in and fade-out keyframes to a visual or text segment."""
    return engine.add_fade(
        project=project,
        segment_id=segment_id,
        fade_in_sec=fade_in_sec,
        fade_out_sec=fade_out_sec,
    )


@mcp.tool()
def list_cached_effects(
    kind: str = "all",
    query: str = "",
    free_only: bool = False,
    limit: int = 50,
    include_unnamed_cache: bool = False,
) -> dict[str, Any]:
    """Search CapCut cloud catalog (468 filters, 116 transitions, 174 animations, 440 video effects) + learned project effects + local cache.

    kind: 'all' | 'filter' | 'video_effect' | 'transition' | 'animation' | 'cached_raw'
    """
    return engine.list_cached_effects(
        kind=kind,
        query=query,
        free_only=free_only,
        limit=limit,
        include_unnamed_cache=include_unnamed_cache,
    )


@mcp.tool()
def add_filter(
    project: str,
    filter_name_or_id: str,
    intensity: float = 0.5,
    start_sec: float = 0.0,
    duration_sec: float | None = None,
    segment_id: str | None = None,
    track_index: int | None = None,
) -> dict[str, Any]:
    """Apply a native CapCut cloud filter (from the 468-filter catalog or raw effect_id) globally on a filter track or directly to a segment.

    intensity: 0.0 to 1.0 (e.g. 0.25 for a subtle film look).
    """
    return engine.add_filter(
        project=project,
        filter_name_or_id=filter_name_or_id,
        intensity=intensity,
        start_sec=start_sec,
        duration_sec=duration_sec,
        segment_id=segment_id,
        track_index=track_index,
    )


@mcp.tool()
def add_animation(
    project: str,
    segment_id: str,
    animation_name_or_id: str,
    kind: str | None = None,
    duration_sec: float = 0.5,
) -> dict[str, Any]:
    """Attach a native CapCut clip animation (in/out/group) by preset name, learned name, or raw effect_id."""
    return engine.add_animation(
        project=project,
        segment_id=segment_id,
        animation_name_or_id=animation_name_or_id,
        kind=kind,
        duration_sec=duration_sec,
    )


@mcp.tool()
def add_video_effect(
    project: str,
    effect_name_or_id: str,
    start_sec: float,
    duration_sec: float,
    track_index: int | None = None,
    adjust_params: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Add a native CapCut video effect on an effect track by learned name (e.g. 'Вихрь желе') or raw effect_id."""
    return engine.add_video_effect(
        project=project,
        effect_name_or_id=effect_name_or_id,
        start_sec=start_sec,
        duration_sec=duration_sec,
        track_index=track_index,
        adjust_params=adjust_params,
    )


@mcp.tool()
def add_color_adjust(
    project: str,
    start_sec: float = 0.0,
    duration_sec: float | None = None,
    track_index: int | None = None,
    temperature: float = 0.0,
    brightness: float = 0.0,
    contrast: float = 0.0,
    saturation: float = 0.0,
    vignette: float = 0.0,
    fade: float = 0.0,
    sharpen: float = 0.0,
    grain: float = 0.0,
    highlight: float = 0.0,
    shadow: float = 0.0,
) -> dict[str, Any]:
    """Add a native CapCut color adjustment layer (DefaultAdjustBundle) on an adjust track."""
    return engine.add_color_adjust(
        project=project,
        start_sec=start_sec,
        duration_sec=duration_sec,
        track_index=track_index,
        temperature=temperature,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        vignette=vignette,
        fade=fade,
        sharpen=sharpen,
        grain=grain,
        highlight=highlight,
        shadow=shadow,
    )


@mcp.tool()
def add_transition(
    project: str,
    segment_id: str,
    duration_sec: float = 0.5,
    transition_name: str = "mix",
) -> dict[str, Any]:
    """Attach a native CapCut transition (mix, dissolve, black_fade, white_flash, pull_in, zoom_in, zoom_out, glare, light_leak, or raw effect_id)."""
    return engine.add_transition(
        project=project,
        segment_id=segment_id,
        duration_sec=duration_sec,
        transition_name=transition_name,
    )


@mcp.tool()
def update_segment(
    project: str,
    segment_id: str,
    start_sec: float | None = None,
    duration_sec: float | None = None,
    source_start_sec: float | None = None,
    volume: float | None = None,
    scale: float | None = None,
    pos_x: float | None = None,
    pos_y: float | None = None,
    rotation: float | None = None,
    alpha: float | None = None,
) -> dict[str, Any]:
    """Update timing, volume, or transform properties of an existing segment."""
    return engine.update_segment(
        project=project,
        segment_id=segment_id,
        start_sec=start_sec,
        duration_sec=duration_sec,
        source_start_sec=source_start_sec,
        volume=volume,
        scale=scale,
        pos_x=pos_x,
        pos_y=pos_y,
        rotation=rotation,
        alpha=alpha,
    )


@mcp.tool()
def delete_segment(project: str, segment_id: str) -> dict[str, Any]:
    """Delete a segment from the timeline and garbage-collect unreferenced materials."""
    return engine.delete_segment(project=project, segment_id=segment_id)


@mcp.tool()
def batch_build_timeline(project: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Atomically assemble a timeline from a declarative spec dictionary.

    spec keys:
      - clear_existing: bool
      - canvas: {width, height, fps?, ratio?}
      - clips: [{file_path, start_sec?, duration_sec?, source_start_sec?, track_index?,
                 fill_mode?, blur_background?, blur_amount?, speed?, volume?, scale?,
                 pos_x?, pos_y?, rotation?, ken_burns?: {start_scale, end_scale, ...},
                 fade_in_sec?, fade_out_sec?, transition?: {name, duration_sec}}]
      - audio_clips: [{file_path, start_sec?, duration_sec?, source_start_sec?,
                       track_index?, volume?, fade_in_sec?, fade_out_sec?, speed?}]
      - texts: [{text, start_sec?, duration_sec?, track_index?, font_size?,
                 color_hex?, stroke_color_hex?, stroke_width?, pos_x?, pos_y?,
                 bold?, italic?, alignment?, fade_in_sec?, fade_out_sec?, font_path?}]
    """
    return engine.batch_build_timeline(project=project, spec=spec)


if __name__ == "__main__":
    mcp.run(transport="stdio")
