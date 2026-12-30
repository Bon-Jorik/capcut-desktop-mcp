"""CapCut 10.1-native draft engine.

Matches the unencrypted multi-timeline layout verified on CapCut Desktop
10.1.0.4336 (`new_version: "199.0.0"`, `version: 360000`).

Writes identically and atomically to:
  - <draft_dir>/draft_content.json
  - <draft_dir>/template-2.tmp
  - <draft_dir>/Timelines/<main_timeline_id>/draft_content.json
  - <draft_dir>/Timelines/<main_timeline_id>/template-2.tmp
and keeps draft_meta_info.json + root_meta_info.json synchronized.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from effects_catalog import (
    ADJUST_BUNDLE_MAP,
    find_default_adjust_bundle_dir,
    list_catalog,
    resolve_effect_spec,
)
from media_probe import probe_media

US = 1_000_000
MAX_BACKUPS = 20

DEFAULT_ROOT_META_PATH = (
    Path(os.environ.get("LOCALAPPDATA", ""))
    / "CapCut"
    / "User Data"
    / "Projects"
    / "com.lveditor.draft"
    / "root_meta_info.json"
)

TRANSITION_PRESETS: dict[str, dict[str, Any]] = {
    "mix": {
        "name": "Mix",
        "effect_id": "6724845717472416269",
        "resource_id": "6724845717472416269",
        "category_id": "34555",
        "category_name": "Basic",
        "is_overlap": True,
    },
    "dissolve": {
        "name": "Dissolve",
        "effect_id": "6724846004274729480",
        "resource_id": "6724846004274729480",
        "category_id": "34555",
        "category_name": "Basic",
        "is_overlap": True,
    },
}

PROPERTY_ALIASES: dict[str, list[str]] = {
    "scale": ["KFTypeScaleX", "KFTypeScaleY"],
    "scale_x": ["KFTypeScaleX"],
    "scale_y": ["KFTypeScaleY"],
    "pos_x": ["KFTypePositionX"],
    "pos_y": ["KFTypePositionY"],
    "position_x": ["KFTypePositionX"],
    "position_y": ["KFTypePositionY"],
    "rotation": ["KFTypeRotation"],
    "alpha": ["KFTypeAlpha"],
    "opacity": ["KFTypeAlpha"],
    "volume": ["KFTypeVolume"],
    "KFTypeScaleX": ["KFTypeScaleX"],
    "KFTypeScaleY": ["KFTypeScaleY"],
    "KFTypePositionX": ["KFTypePositionX"],
    "KFTypePositionY": ["KFTypePositionY"],
    "KFTypeRotation": ["KFTypeRotation"],
    "KFTypeAlpha": ["KFTypeAlpha"],
    "KFTypeVolume": ["KFTypeVolume"],
}

EMPTY_MATERIAL_LISTS = [
    "flowers", "videos", "tail_leaders", "audios", "images", "texts",
    "effects", "stickers", "canvases", "transitions", "audio_effects",
    "audio_fades", "beats", "material_animations", "placeholders",
    "placeholder_infos", "speeds", "common_mask", "chromas",
    "text_templates", "realtime_denoises", "audio_pannings",
    "audio_pitch_shifts", "video_trackings", "hsl", "drafts",
    "color_curves", "hsl_curves", "primary_color_wheels",
    "log_color_wheels", "video_effects", "ai_text_effects",
    "ai_generate_holders", "audio_balances", "handwrites",
    "manual_deformations", "manual_beautys", "plugin_effects",
    "sound_channel_mappings", "green_screens", "shapes",
    "material_colors", "digital_humans", "digital_human_model_dressing",
    "smart_crops", "ai_translates", "audio_track_indexes", "loudnesses",
    "vocal_beautifys", "vocal_separations", "smart_relights", "time_marks",
    "multi_language_refs", "video_shadows", "video_strokes", "video_radius",
]


def _uid_upper() -> str:
    """CapCut UUID format: uppercase hex with lowercase version-4-like segment."""
    raw = str(uuid.uuid4()).upper()
    parts = raw.split("-")
    parts[2] = parts[2].lower()
    return "-".join(parts)


def _uid_lower() -> str:
    return str(uuid.uuid4()).lower()


def _now_us() -> int:
    return int(time.time() * US)


def _fwd(path: str | Path) -> str:
    return str(path).replace("\\", "/")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".mcp_tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def _atomic_write_json(path: Path, data: Any, compact: bool = True) -> None:
    if compact:
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
    _atomic_write_text(path, payload)


def _find_default_font() -> str:
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        apps_dir = Path(local_appdata) / "CapCut" / "Apps"
        if apps_dir.is_dir():
            candidates = sorted(
                apps_dir.glob("*/Resources/Font/SystemFont/NotoSans-Regular.ttf"),
                reverse=True,
            )
            if candidates:
                return _fwd(candidates[0])
            fallback = sorted(
                apps_dir.glob("*/Resources/Font/SystemFont/CapCutSansText-Regular.otf"),
                reverse=True,
            )
            if fallback:
                return _fwd(fallback[0])
    win_arial = Path(r"C:\Windows\Fonts\arial.ttf")
    if win_arial.is_file():
        return _fwd(win_arial)
    return ""


def _parse_hex_color(color: str) -> list[float]:
    c = (color or "#FFFFFF").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return [1.0, 1.0, 1.0]
    try:
        r = int(c[0:2], 16) / 255.0
        g = int(c[2:4], 16) / 255.0
        b = int(c[4:6], 16) / 255.0
        return [round(r, 6), round(g, 6), round(b, 6)]
    except ValueError:
        return [1.0, 1.0, 1.0]


def is_capcut_running() -> bool:
    """Return True if CapCut.exe is currently running on Windows."""
    if os.name != "nt":
        return False
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        return "capcut.exe" in (proc.stdout or "").lower()
    except Exception:
        return False


def is_project_locked(draft_dir: Path) -> bool:
    """Return True if CapCut currently holds a file lock on <draft_dir>/.locked."""
    if os.name != "nt":
        return False
    lock_file = draft_dir / ".locked"
    if not lock_file.is_file():
        return False
    import msvcrt

    fd: int | None = None
    try:
        fd = os.open(str(lock_file), os.O_RDWR)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _platform_block() -> dict[str, Any]:
    return {
        "os": "windows",
        "os_version": "10.0.22631",
        "app_id": 359289,
        "app_version": "10.1.0",
        "app_source": "cc",
        "device_id": "",
        "hard_disk_id": "",
        "mac_address": "",
    }


def _new_draft_content(timeline_id: str, width: int = 1920, height: int = 1080, fps: float = 30.0) -> dict[str, Any]:
    return {
        "id": timeline_id,
        "version": 360000,
        "new_version": "199.0.0",
        "name": "",
        "duration": 0,
        "create_time": 0,
        "update_time": 0,
        "fps": float(fps),
        "is_drop_frame_timecode": False,
        "color_space": -1,
        "config": {
            "video_mute": False,
            "record_audio_last_index": 1,
            "extract_audio_last_index": 1,
            "original_sound_last_index": 1,
            "subtitle_recognition_id": "",
            "subtitle_taskinfo": [],
            "lyrics_recognition_id": "",
            "lyrics_taskinfo": [],
            "subtitle_sync": True,
            "lyrics_sync": True,
            "voice_change_sync": False,
            "sticker_max_index": 1,
            "adjust_max_index": 1,
            "material_save_mode": 0,
            "export_range": None,
            "maintrack_adsorb": True,
            "combination_max_index": 1,
            "attachment_info": [],
            "zoom_info_params": None,
            "system_font_list": [],
            "multi_language_mode": "none",
            "multi_language_main": "none",
            "multi_language_current": "none",
            "multi_language_list": [],
            "subtitle_keywords_config": None,
            "use_float_render": False,
            "hdr_vivid": False,
        },
        "canvas_config": {
            "ratio": "original",
            "width": int(width),
            "height": int(height),
            "background": None,
        },
        "tracks": [],
        "group_container": None,
        "materials": {k: [] for k in EMPTY_MATERIAL_LISTS},
        "keyframes": {
            "videos": [],
            "audios": [],
            "texts": [],
            "stickers": [],
            "filters": [],
            "adjusts": [],
            "handwrites": [],
            "effects": [],
        },
        "keyframe_graph_list": [],
        "platform": _platform_block(),
        "last_modified_platform": _platform_block(),
        "mutable_config": None,
        "cover": None,
        "retouch_cover": None,
        "extra_info": None,
        "relationships": [],
        "mixed_track_mode_on": False,
        "render_index_track_mode_on": True,
        "free_render_index_mode_on": False,
        "static_cover_image_path": "",
        "source": "default",
        "time_marks": None,
        "path": "",
        "lyrics_effects": [],
        "uneven_animation_template_info": {
            "composition": "",
            "content": "",
            "order": "",
            "sub_template_info_list": [],
        },
        "draft_type": "video",
        "smart_ads_info": {"page_from": "", "routine": "", "draft_url": ""},
        "function_assistant_info": {
            "smart_rec_applied": False,
            "fixed_rec_applied": False,
            "auto_adjust": False,
            "auto_adjust_segid_list": [],
            "color_correction": False,
            "color_correction_segid_list": [],
            "enhance_quality": False,
            "smooth_slow_motion": False,
            "deflicker_segid_list": [],
            "video_noise_segid_list": [],
            "enhance_quality_segid_list": [],
            "smart_segid_list": [],
            "retouch": False,
            "retouch_segid_list": [],
            "enhande_voice": False,
            "enhance_voice_segid_list": [],
            "audio_noise_segid_list": [],
            "auto_caption": False,
            "auto_caption_segid_list": [],
            "auto_caption_template_id": "",
            "caption_opt": False,
            "caption_opt_segid_list": [],
            "eye_correction": False,
            "eye_correction_segid_list": [],
            "normalize_loudness": False,
            "normalize_loudness_segid_list": [],
            "normalize_loudness_audio_denoise_segid_list": [],
            "auto_adjust_fixed": False,
            "auto_adjust_fixed_value": 50.0,
            "color_correction_fixed": False,
            "color_correction_fixed_value": 50.0,
            "normalize_loudness_fixed": False,
            "enhande_voice_fixed": False,
            "retouch_fixed": False,
            "enhance_quality_fixed": False,
            "smooth_slow_motion_fixed": False,
            "fps": {"num": 0, "den": 1},
        },
    }


def _new_draft_meta_info(draft_id: str, name: str, draft_dir: Path, drafts_root: Path, now_us: int) -> dict[str, Any]:
    drive = draft_dir.drive or ""
    return {
        "cloud_draft_cover": False,
        "cloud_draft_sync": False,
        "cloud_package_completed_time": "",
        "draft_cloud_capcut_purchase_info": "",
        "draft_cloud_last_action_download": False,
        "draft_cloud_package_type": "",
        "draft_cloud_purchase_info": "",
        "draft_cloud_template_id": "",
        "draft_cloud_tutorial_info": "",
        "draft_cloud_videocut_purchase_info": "",
        "draft_cover": "draft_cover.jpg",
        "draft_deeplink_url": "",
        "draft_enterprise_info": {
            "draft_enterprise_extra": "",
            "draft_enterprise_id": "",
            "draft_enterprise_name": "",
            "enterprise_material": [],
        },
        "draft_fold_path": _fwd(draft_dir),
        "draft_has_unfinished_aigc_video_effect": False,
        "draft_id": draft_id,
        "draft_is_ae_produce": False,
        "draft_is_ai_packaging_used": False,
        "draft_is_ai_shorts": False,
        "draft_is_ai_translate": False,
        "draft_is_article_video_draft": False,
        "draft_is_cloud_temp_draft": False,
        "draft_is_from_deeplink": "false",
        "draft_is_infinite_canvas_draft": False,
        "draft_is_invisible": False,
        "draft_is_pippit_draft": False,
        "draft_is_web_article_video": False,
        "draft_materials": [
            {"type": 0, "value": []},
            {"type": 1, "value": []},
            {"type": 2, "value": []},
            {"type": 3, "value": []},
            {"type": 6, "value": []},
        ],
        "draft_materials_copied_info": [],
        "draft_name": name,
        "draft_need_rename_folder": False,
        "draft_new_version": "",
        "draft_removable_storage_device": drive,
        "draft_root_path": str(drafts_root),
        "draft_segment_extra_info": [],
        "draft_timeline_materials_size_": 0,
        "draft_type": "",
        "draft_web_article_video_enter_from": "",
        "pippit_avatar_url": "",
        "pippit_extra_info": "",
        "pippit_id": "",
        "pippit_user_name": "",
        "tm_draft_cloud_completed": "",
        "tm_draft_cloud_entry_id": -1,
        "tm_draft_cloud_modified": 0,
        "tm_draft_cloud_parent_entry_id": -1,
        "tm_draft_cloud_space_id": -1,
        "tm_draft_cloud_user_id": -1,
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "tm_draft_removed": 0,
        "tm_duration": 0,
    }


def _new_root_store_entry(draft_id: str, name: str, draft_dir: Path, drafts_root: Path, now_us: int, duration_us: int = 0, mat_size: int = 0) -> dict[str, Any]:
    fwd_dir = _fwd(draft_dir)
    return {
        "cloud_draft_cover": False,
        "cloud_draft_sync": False,
        "draft_cloud_last_action_download": False,
        "draft_cloud_purchase_info": "",
        "draft_cloud_template_id": "",
        "draft_cloud_tutorial_info": "",
        "draft_cloud_videocut_purchase_info": "",
        "draft_cover": f"{fwd_dir}\\draft_cover.jpg",
        "draft_fold_path": fwd_dir,
        "draft_id": draft_id,
        "draft_is_ai_shorts": False,
        "draft_is_cloud_temp_draft": False,
        "draft_is_infinite_canvas_draft": False,
        "draft_is_invisible": False,
        "draft_is_pippit_draft": False,
        "draft_is_web_article_video": False,
        "draft_json_file": f"{fwd_dir}\\draft_content.json",
        "draft_name": name,
        "draft_new_version": "",
        "draft_root_path": str(drafts_root),
        "draft_timeline_materials_size": mat_size,
        "draft_type": "",
        "draft_web_article_video_enter_from": "",
        "pippit_avatar_url": "",
        "pippit_extra_info": "",
        "pippit_id": "",
        "pippit_user_name": "",
        "streaming_edit_draft_ready": True,
        "tm_draft_cloud_completed": "",
        "tm_draft_cloud_entry_id": -1,
        "tm_draft_cloud_modified": 0,
        "tm_draft_cloud_parent_entry_id": -1,
        "tm_draft_cloud_space_id": -1,
        "tm_draft_cloud_user_id": -1,
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "tm_draft_removed": 0,
        "tm_duration": duration_us,
    }


def _new_video_material(meta: dict[str, Any]) -> dict[str, Any]:
    is_photo = meta["media_type"] == "photo"
    return {
        "id": _uid_upper(),
        "unique_id": "",
        "type": "photo" if is_photo else "video",
        "duration": int(meta["duration_us"]),
        "path": _fwd(meta["path"]),
        "media_path": "",
        "local_id": "",
        "has_audio": False if is_photo else bool(meta.get("has_audio", False)),
        "reverse_path": "",
        "intensifies_path": "",
        "reverse_intensifies_path": "",
        "intensifies_audio_path": "",
        "cartoon_path": "",
        "width": int(meta["width"]),
        "height": int(meta["height"]),
        "category_id": "",
        "category_name": "local",
        "material_id": "",
        "material_name": meta["name"],
        "material_url": "",
        "crop": {
            "upper_left_x": 0.0,
            "upper_left_y": 0.0,
            "upper_right_x": 1.0,
            "upper_right_y": 0.0,
            "lower_left_x": 0.0,
            "lower_left_y": 1.0,
            "lower_right_x": 1.0,
            "lower_right_y": 1.0,
        },
        "crop_ratio": "free",
        "audio_fade": None,
        "crop_scale": 1.0,
        "extra_type_option": 0,
        "stable": {"stable_level": 0, "matrix_path": "", "time_range": {"start": 0, "duration": 0}},
        "matting": {
            "flag": 0,
            "path": "",
            "interactiveTime": [],
            "has_use_quick_brush": False,
            "strokes": [],
            "has_use_quick_eraser": False,
            "expansion": 0,
            "feather": 0,
            "reverse": False,
            "custom_matting_id": "",
            "enable_matting_stroke": False,
            "is_clould": False,
            "mask_video_path": "",
            "cloud_product_fps": 0.0,
            "usage": "",
        },
        "source": 0,
        "source_platform": 0,
        "formula_id": "",
        "check_flag": 62978047,
        "video_algorithm": {
            "algorithms": [],
            "time_range": None,
            "path": "",
            "gameplay_configs": [],
            "ai_in_painting_config": [],
            "complement_frame_config": None,
            "motion_blur_config": None,
            "deflicker": None,
            "noise_reduction": None,
            "quality_enhance": None,
            "super_resolution": None,
            "ai_background_configs": [],
            "smart_complement_frame": None,
            "aigc_generate": None,
            "aigc_generate_list": [],
            "mouth_shape_driver": None,
            "ai_expression_driven": None,
            "ai_motion_driven": None,
            "image_interpretation": None,
            "story_video_modify_video_config": {
                "task_id": "",
                "is_overwrite_last_video": False,
                "tracker_task_id": "",
                "generate_id": "",
                "generate_card_id": "",
            },
            "skip_algorithm_index": [],
        },
        "is_unified_beauty_mode": False,
        "is_set_beauty_mode": False,
        "object_locked": None,
        "smart_motion": None,
        "multi_camera_info": None,
        "freeze": None,
        "picture_from": "none",
        "picture_set_category_id": "",
        "picture_set_category_name": "",
        "team_id": "",
        "local_material_id": "",
        "origin_material_id": "",
        "request_id": "",
        "has_sound_separated": False,
        "is_text_edit_overdub": False,
        "is_ai_generate_content": False,
        "is_video_copilot_aigc_content": False,
        "aigc_type": "none",
        "is_copyright": False,
        "aigc_history_id": "",
        "aigc_item_id": "",
        "local_material_from": "",
        "smart_match_info": None,
        "beauty_face_preset_infos": [],
        "beauty_body_preset_id": "",
        "beauty_face_auto_preset": {"preset_id": "", "name": "", "rate_map": "", "scene": ""},
        "beauty_face_auto_preset_infos": [],
        "beauty_body_auto_preset": None,
        "live_photo_timestamp": -1,
        "live_photo_cover_path": "",
        "content_feature_info": None,
        "corner_pin": None,
        "surface_trackings": [],
        "video_mask_stroke": {
            "resource_id": "",
            "path": "",
            "type": "",
            "color": "",
            "size": 0.0,
            "alpha": 0.0,
            "distance": 0.0,
            "texture": 0.0,
            "horizontal_shift": 0.0,
            "vertical_shift": 0.0,
        },
        "video_mask_shadow": {
            "resource_id": "",
            "path": "",
            "color": "",
            "alpha": 0.0,
            "blur": 0.0,
            "distance": 0.0,
            "angle": 0.0,
        },
        "pre_applied_vip_materials": [],
        "workflow_node_id": "",
    }


def _new_audio_material(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": _uid_upper(),
        "unique_id": "",
        "type": "extract_music",
        "name": meta["name"],
        "duration": int(meta["duration_us"]),
        "path": _fwd(meta["path"]),
        "category_name": "local",
        "wave_points": [],
        "music_id": "",
        "app_id": 0,
        "text_id": "",
        "tone_type": "",
        "source_platform": 0,
        "video_id": "",
        "effect_id": "",
        "resource_id": "",
        "third_resource_id": "",
        "category_id": "",
        "intensifies_path": "",
        "formula_id": "",
        "check_flag": 1,
        "team_id": "",
        "local_material_id": "",
        "tone_speaker": "",
        "mock_tone_speaker": "",
        "tone_effect_id": "",
        "tone_effect_name": "",
        "tone_platform": "",
        "cloned_model_type": "",
        "tone_category_id": "",
        "tone_category_name": "",
        "tone_second_category_id": "",
        "tone_second_category_name": "",
        "tone_emotion_name_key": "",
        "tone_emotion_style": "",
        "tone_emotion_role": "",
        "tone_emotion_scale": 0.0,
        "tone_emotion_selection": "",
        "search_id": "",
        "copyright_limit_type": "none",
        "is_ugc": False,
        "is_ai_clone_tone": False,
        "is_ai_clone_tone_post": False,
        "is_text_edit_overdub": False,
        "tts_task_id": "",
        "tts_generate_scene": "",
        "ai_music_type": 0,
        "ai_music_generate_scene": 0,
        "ai_music_sub_type": 0,
        "query": "",
        "lyric_type": 0,
        "source_from": "",
        "sound_separate_type": "",
        "similiar_music_info": {"original_song_id": "", "original_song_name": ""},
        "pgc_id": "",
        "pgc_name": "",
        "ugc_artist_name": "",
        "ugc_artist_id": "",
        "ugc_avatar_url": "",
        "music_source": "",
        "aigc_history_id": "",
        "aigc_item_id": "",
        "workflow_node_id": "",
    }


def _new_base_segment(
    material_id: str,
    source_start_us: int,
    source_dur_us: int,
    target_start_us: int,
    target_dur_us: int,
    extra_refs: list[str],
    *,
    is_audio: bool = False,
    is_text: bool = False,
    speed: float = 1.0,
    volume: float = 1.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    pos_x: float = 0.0,
    pos_y: float = 0.0,
    rotation: float = 0.0,
    alpha: float = 1.0,
    render_index: int = 0,
    track_render_index: int = 0,
) -> dict[str, Any]:
    clip: dict[str, Any] | None
    uniform_scale: dict[str, Any] | None
    if is_audio:
        clip = None
        uniform_scale = None
        hdr_settings = None
        enable_lut = False
        enable_adjust = False
    else:
        clip = {
            "scale": {"x": float(scale_x), "y": float(scale_y)},
            "rotation": float(rotation),
            "rotation3d": [],
            "transform": {"x": float(pos_x), "y": float(pos_y)},
            "flip": {"vertical": False, "horizontal": False},
            "alpha": float(alpha),
        }
        uniform_scale = {"on": True, "value": 1.0}
        hdr_settings = None if is_text else {"mode": 1, "intensity": 1.0, "nits": 1000}
        enable_lut = not is_text
        enable_adjust = not is_text

    return {
        "id": _uid_upper(),
        "source_timerange": (
            None
            if is_text
            else {"start": int(source_start_us), "duration": int(source_dur_us)}
        ),
        "target_timerange": {"start": int(target_start_us), "duration": int(target_dur_us)},
        "render_timerange": {"start": 0, "duration": 0},
        "desc": "",
        "state": 0,
        "speed": float(speed),
        "is_loop": False,
        "is_tone_modify": False,
        "reverse": False,
        "intensifies_audio": False,
        "cartoon": False,
        "volume": float(volume),
        "last_nonzero_volume": float(volume if volume > 0 else 1.0),
        "clip": clip,
        "uniform_scale": uniform_scale,
        "material_id": material_id,
        "extra_material_refs": list(extra_refs),
        "render_index": int(render_index),
        "keyframe_refs": [],
        "enable_lut": enable_lut,
        "enable_adjust": enable_adjust,
        "enable_hsl": False,
        "visible": True,
        "group_id": "",
        "enable_color_curves": True,
        "enable_hsl_curves": True,
        "track_render_index": int(track_render_index),
        "hdr_settings": hdr_settings,
        "hdr_vivid_settings": None,
        "enable_color_wheels": True,
        "track_attribute": 0,
        "is_placeholder": False,
        "template_id": "",
        "enable_smart_color_adjust": False,
        "template_scene": "default",
        "common_keyframes": [],
        "caption_info": None,
        "responsive_layout": {
            "enable": False,
            "target_follow": "",
            "size_layout": 0,
            "horizontal_pos_layout": 0,
            "vertical_pos_layout": 0,
        },
        "enable_color_match_adjust": False,
        "enable_color_correct_adjust": False,
        "enable_adjust_mask": False,
        "raw_segment_id": "",
        "lyric_keyframes": None,
        "enable_video_mask": True,
        "digital_human_template_group_id": "",
        "color_correct_alg_result": "",
        "source": "segmentsourcenormal",
        "enable_mask_stroke": False,
        "enable_mask_shadow": False,
        "enable_color_adjust_pro": False,
        "segment_color_tag": "",
        "lumi_occlusion": None,
    }


def _new_kf_point(time_offset_us: int, value: float) -> dict[str, Any]:
    return {
        "id": _uid_upper(),
        "curveType": "Line",
        "graphID": "",
        "left_control": {"x": 0.0, "y": 0.0},
        "right_control": {"x": 0.0, "y": 0.0},
        "string_value": "",
        "time_offset": int(max(0, time_offset_us)),
        "values": [float(value)],
    }


def _set_segment_keyframes(seg: dict[str, Any], prop: str, points: list[tuple[int, float]]) -> None:
    """Set (replacing any prior group for the same property) sorted keyframes on a segment."""
    sorted_pts = sorted(points, key=lambda x: x[0])
    kfs = seg.setdefault("common_keyframes", [])
    kfs[:] = [g for g in kfs if g.get("property_type") != prop]
    kfs.append(
        {
            "id": _uid_upper(),
            "property_type": prop,
            "material_id": "",
            "keyframe_list": [_new_kf_point(t_us, val) for t_us, val in sorted_pts],
        }
    )


def _compute_cover_scale(canvas_w: int, canvas_h: int, media_w: int, media_h: int) -> float:
    if canvas_w <= 0 or canvas_h <= 0 or media_w <= 0 or media_h <= 0:
        return 1.0
    fit = min(canvas_w / media_w, canvas_h / media_h)
    cov = max(canvas_w / media_w, canvas_h / media_h)
    return round(cov / fit, 6) if fit > 0 else 1.0


def _ensure_track(dc: dict[str, Any], track_type: str, track_index: int | None = None) -> tuple[int, dict[str, Any], int]:
    """Ensure a track of `track_type` exists and return (global_idx, track, same_type_layer_idx).

    When `track_index` is specified, additional tracks of `track_type` are appended
    as needed so multi-layer video overlays (triptychs, masks, outro cards) get
    distinct tracks with `flag=2` for overlay video tracks >= 1 (matching CapCut 10.1).
    """
    tracks = dc.setdefault("tracks", [])
    same_type = [(i, t) for i, t in enumerate(tracks) if t.get("type") == track_type]

    if track_index is None:
        if same_type:
            return same_type[0][0], same_type[0][1], 0
        new_track = {
            "attribute": 0,
            "flag": 0,
            "id": _uid_upper(),
            "is_default_name": True,
            "name": "",
            "segments": [],
            "type": track_type,
        }
        tracks.append(new_track)
        return len(tracks) - 1, new_track, 0

    if track_index < 0:
        raise ValueError(f"track_index must be >= 0, got {track_index}")

    while len(same_type) <= track_index:
        layer_idx = len(same_type)
        flag = 2 if (track_type == "video" and layer_idx >= 1) else 0
        new_track = {
            "attribute": 0,
            "flag": flag,
            "id": _uid_upper(),
            "is_default_name": True,
            "name": "",
            "segments": [],
            "type": track_type,
        }
        tracks.append(new_track)
        same_type.append((len(tracks) - 1, new_track))

    g_idx, tr = same_type[track_index]
    return g_idx, tr, track_index


def _find_segment(dc: dict[str, Any], segment_id: str) -> tuple[int, dict[str, Any], int, dict[str, Any]]:
    for ti, tr in enumerate(dc.get("tracks", [])):
        for si, seg in enumerate(tr.get("segments", [])):
            if seg.get("id") == segment_id:
                return ti, tr, si, seg
    raise KeyError(f"Segment not found: {segment_id}")


class CapCutEngine:
    """High-level manager for CapCut 10.1 desktop drafts."""

    def __init__(
        self,
        root_meta_path: str | Path | None = None,
        drafts_root: str | Path | None = None,
    ) -> None:
        self.root_meta_path = Path(root_meta_path) if root_meta_path else DEFAULT_ROOT_META_PATH
        self._explicit_drafts_root = Path(drafts_root) if drafts_root else None

    def _read_root_meta(self) -> dict[str, Any]:
        if self.root_meta_path.is_file():
            with open(self.root_meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {
            "all_draft_store": [],
            "draft_ids": 0,
            "root_path": _fwd(self.root_meta_path.parent),
        }

    def _write_root_meta(self, meta: dict[str, Any]) -> None:
        _atomic_write_json(self.root_meta_path, meta, compact=True)

    def get_drafts_root(self) -> Path:
        if self._explicit_drafts_root:
            return self._explicit_drafts_root
        rm = self._read_root_meta()
        for entry in rm.get("all_draft_store", []):
            drp = entry.get("draft_root_path")
            if drp and Path(drp).is_dir():
                return Path(drp)
        return self.root_meta_path.parent

    def list_projects(self) -> dict[str, Any]:
        rm = self._read_root_meta()
        drafts_root = self.get_drafts_root()
        projects: list[dict[str, Any]] = []
        for entry in rm.get("all_draft_store", []):
            fold = entry.get("draft_fold_path", "")
            projects.append(
                {
                    "name": entry.get("draft_name", ""),
                    "draft_id": entry.get("draft_id", ""),
                    "path": fold,
                    "exists": Path(fold).is_dir() if fold else False,
                    "duration_sec": round(int(entry.get("tm_duration", 0)) / US, 3),
                    "modified_us": entry.get("tm_draft_modified", 0),
                    "materials_size_bytes": entry.get("draft_timeline_materials_size", 0),
                }
            )
        return {
            "root_meta_path": _fwd(self.root_meta_path),
            "drafts_root": _fwd(drafts_root),
            "capcut_running": is_capcut_running(),
            "count": len(projects),
            "projects": projects,
        }

    def resolve_project(self, project_ref: str) -> Path:
        p = Path(project_ref)
        if p.is_dir() and (p / "draft_content.json").is_file():
            return p.resolve()

        rm = self._read_root_meta()
        for entry in rm.get("all_draft_store", []):
            if entry.get("draft_name") == project_ref or entry.get("draft_id") == project_ref:
                fold = entry.get("draft_fold_path", "")
                if fold and Path(fold).is_dir():
                    return Path(fold).resolve()

        candidate = self.get_drafts_root() / project_ref
        if candidate.is_dir():
            return candidate.resolve()

        raise FileNotFoundError(f"CapCut project not found: {project_ref}")

    def load_project(self, project_ref: str) -> dict[str, Any]:
        draft_dir = self.resolve_project(project_ref)
        tl_project_path = draft_dir / "Timelines" / "project.json"
        timelines_project: dict[str, Any] | None = None
        main_timeline_id: str | None = None
        dc_path = draft_dir / "draft_content.json"

        if tl_project_path.is_file():
            with open(tl_project_path, "r", encoding="utf-8") as f:
                timelines_project = json.load(f)
            main_timeline_id = timelines_project.get("main_timeline_id")
            if main_timeline_id:
                tl_dc_path = draft_dir / "Timelines" / main_timeline_id / "draft_content.json"
                if tl_dc_path.is_file():
                    dc_path = tl_dc_path

        with open(dc_path, "r", encoding="utf-8") as f:
            draft_content = json.load(f)

        meta_path = draft_dir / "draft_meta_info.json"
        if meta_path.is_file():
            with open(meta_path, "r", encoding="utf-8") as f:
                draft_meta = json.load(f)
        else:
            draft_meta = _new_draft_meta_info(
                _uid_upper(), draft_dir.name, draft_dir, draft_dir.parent, _now_us()
            )

        return {
            "draft_dir": draft_dir,
            "main_timeline_id": main_timeline_id,
            "draft_content": draft_content,
            "draft_meta": draft_meta,
            "timelines_project": timelines_project,
        }

    def _backup_draft(self, draft_dir: Path) -> Path | None:
        src = draft_dir / "draft_content.json"
        if not src.is_file():
            return None
        bdir = draft_dir / ".mcp_backups"
        bdir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03d}"
        dst = bdir / f"draft_content_{ts}.json"
        shutil.copy2(src, dst)

        backups = sorted(bdir.glob("draft_content_*.json"))
        for old in backups[:-MAX_BACKUPS]:
            try:
                old.unlink()
            except OSError:
                pass
        return dst

    def _sync_draft_meta_materials(self, dm: dict[str, Any], dc: dict[str, Any], now_us: int) -> int:
        buckets = dm.setdefault("draft_materials", [{"type": 0, "value": []}])
        type0 = None
        for b in buckets:
            if b.get("type") == 0:
                type0 = b
                break
        if type0 is None:
            type0 = {"type": 0, "value": []}
            buckets.insert(0, type0)

        existing_by_path: dict[str, dict[str, Any]] = {}
        for item in type0.get("value", []):
            fp = item.get("file_Path", "")
            if fp:
                existing_by_path[_fwd(fp).lower()] = item

        mats = dc.get("materials", {})
        new_items: list[dict[str, Any]] = []
        seen: set[str] = set()
        total_size = 0
        now_sec = int(now_us // US)

        def register(fp_raw: str, metetype: str, duration_us: int, width: int, height: int, extra_info: str) -> None:
            nonlocal total_size
            if not fp_raw:
                return
            fp = _fwd(fp_raw)
            key = fp.lower()
            if key in seen:
                return
            seen.add(key)
            p = Path(fp)
            if p.is_file():
                try:
                    total_size += p.stat().st_size
                except OSError:
                    pass
            if key in existing_by_path:
                entry = copy.deepcopy(existing_by_path[key])
                entry["duration"] = int(duration_us)
                entry["width"] = int(width)
                entry["height"] = int(height)
                entry["roughcut_time_range"] = {"duration": int(duration_us), "start": 0}
                new_items.append(entry)
            else:
                new_items.append(
                    {
                        "ai_group_type": "",
                        "create_time": now_sec,
                        "duration": int(duration_us),
                        "enter_from": 0,
                        "extra_info": extra_info or p.name,
                        "file_Path": fp,
                        "height": int(height),
                        "id": _uid_lower(),
                        "import_time": now_sec,
                        "import_time_ms": now_us,
                        "item_source": 1,
                        "material_color_tag": "",
                        "md5": "",
                        "metetype": metetype,
                        "roughcut_time_range": {"duration": int(duration_us), "start": 0},
                        "sub_time_range": {"duration": -1, "start": -1},
                        "type": 0,
                        "width": int(width),
                    }
                )

        for v in mats.get("videos", []):
            mt = "photo" if v.get("type") == "photo" else "video"
            register(
                v.get("path", ""),
                mt,
                int(v.get("duration", 0)),
                int(v.get("width", 0)),
                int(v.get("height", 0)),
                v.get("material_name", ""),
            )
        for a in mats.get("audios", []):
            register(
                a.get("path", ""),
                "music",
                int(a.get("duration", 0)),
                0,
                0,
                a.get("name", ""),
            )

        type0["value"] = new_items
        return total_size

    def save_project(self, ctx: dict[str, Any], *, make_backup: bool = True) -> dict[str, Any]:
        draft_dir: Path = ctx["draft_dir"]
        dc: dict[str, Any] = ctx["draft_content"]
        dm: dict[str, Any] = ctx["draft_meta"]
        main_tid: str | None = ctx.get("main_timeline_id")
        now_us = _now_us()

        if make_backup:
            self._backup_draft(draft_dir)

        max_end = 0
        for tr in dc.get("tracks", []):
            for seg in tr.get("segments", []):
                trange = seg.get("target_timerange") or {}
                end = int(trange.get("start", 0)) + int(trange.get("duration", 0))
                if end > max_end:
                    max_end = end

        dc["duration"] = max_end
        dc["update_time"] = now_us

        locked = is_project_locked(draft_dir)

        serialized = json.dumps(dc, ensure_ascii=False, separators=(",", ":"))
        _atomic_write_text(draft_dir / "draft_content.json", serialized)
        _atomic_write_text(draft_dir / "template-2.tmp", serialized)
        if (draft_dir / "draft_content.json.bak").is_file():
            _atomic_write_text(draft_dir / "draft_content.json.bak", serialized)

        if main_tid:
            tl_dir = draft_dir / "Timelines" / main_tid
            if tl_dir.is_dir():
                _atomic_write_text(tl_dir / "draft_content.json", serialized)
                _atomic_write_text(tl_dir / "template-2.tmp", serialized)
                if (tl_dir / "draft_content.json.bak").is_file():
                    _atomic_write_text(tl_dir / "draft_content.json.bak", serialized)

        tl_proj = ctx.get("timelines_project")
        if tl_proj is not None:
            tl_proj["update_time"] = now_us
            _atomic_write_json(draft_dir / "Timelines" / "project.json", tl_proj, compact=True)

        mat_size = self._sync_draft_meta_materials(dm, dc, now_us)
        dm["tm_duration"] = max_end
        dm["tm_draft_modified"] = now_us
        dm["draft_timeline_materials_size_"] = mat_size
        _atomic_write_json(draft_dir / "draft_meta_info.json", dm, compact=True)

        # Synchronize root_meta_info.json
        rm = self._read_root_meta()
        store = rm.setdefault("all_draft_store", [])
        draft_id = dm.get("draft_id", "")
        draft_name = dm.get("draft_name", draft_dir.name)
        matched = False
        for entry in store:
            if (draft_id and entry.get("draft_id") == draft_id) or entry.get("draft_name") == draft_name:
                entry["tm_duration"] = max_end
                entry["tm_draft_modified"] = now_us
                entry["draft_timeline_materials_size"] = mat_size
                matched = True
                break
        if not matched:
            store.insert(
                0,
                _new_root_store_entry(
                    draft_id or _uid_upper(),
                    draft_name,
                    draft_dir,
                    draft_dir.parent,
                    now_us,
                    duration_us=max_end,
                    mat_size=mat_size,
                ),
            )
            rm["draft_ids"] = len(store)
        self._write_root_meta(rm)

        result: dict[str, Any] = {
            "project": draft_name,
            "path": _fwd(draft_dir),
            "duration_us": max_end,
            "duration_sec": round(max_end / US, 3),
            "materials_size_bytes": mat_size,
            "project_locked": locked,
        }
        if locked:
            result["project_open_warning"] = (
                "This project is currently OPEN in CapCut (.locked is held). "
                "When CapCut closes this project, it will overwrite disk edits with its in-memory state."
            )
        if is_capcut_running():
            result["capcut_running_warning"] = (
                "CapCut.exe appears to be running. Close and reopen the project in CapCut "
                "so it reloads the updated draft files."
            )
        return result

    def create_project(
        self,
        name: str,
        width: int = 1920,
        height: int = 1080,
        fps: float = 30.0,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        drafts_root = self.get_drafts_root()
        draft_dir = drafts_root / name
        if draft_dir.exists():
            if not overwrite:
                raise FileExistsError(f"Project folder already exists: {draft_dir}")
            shutil.rmtree(draft_dir)

        now_us = _now_us()
        draft_id = _uid_upper()
        timeline_id = _uid_upper()
        project_id = _uid_upper()

        (draft_dir / "Resources").mkdir(parents=True, exist_ok=True)
        (draft_dir / "common_attachment").mkdir(parents=True, exist_ok=True)
        tl_dir = draft_dir / "Timelines" / timeline_id
        (tl_dir / "common_attachment").mkdir(parents=True, exist_ok=True)

        dc = _new_draft_content(timeline_id, width=width, height=height, fps=fps)
        dm = _new_draft_meta_info(draft_id, name, draft_dir, drafts_root, now_us)
        tl_proj = {
            "config": {
                "color_space": -1,
                "hdr_vivid": False,
                "mixed_track_mode_on": False,
                "render_index_track_mode_on": False,
                "use_float_render": False,
            },
            "create_time": now_us,
            "id": project_id,
            "main_timeline_id": timeline_id,
            "timelines": [
                {
                    "create_time": now_us,
                    "id": timeline_id,
                    "is_marked_delete": False,
                    "name": "Timeline 01",
                    "update_time": now_us,
                }
            ],
            "update_time": now_us,
            "version": 0,
        }

        _atomic_write_json(draft_dir / "Timelines" / "project.json", tl_proj, compact=True)
        _atomic_write_json(
            draft_dir / "common_attachment" / "attachment_id_mapping.json",
            {"id_mapping": {}},
            compact=True,
        )
        _atomic_write_json(
            tl_dir / "common_attachment" / "attachment_id_mapping.json",
            {"id_mapping": {}},
            compact=True,
        )
        _atomic_write_json(
            draft_dir / "draft_agency_config.json",
            {
                "is_auto_agency_enabled": False,
                "is_auto_agency_popup": False,
                "is_single_agency_mode": False,
                "marterials": None,
                "use_converter": False,
                "video_resolution": 720,
            },
            compact=True,
        )
        _atomic_write_text(draft_dir / "draft_biz_config.json", "")
        _atomic_write_text(
            draft_dir / "draft_settings",
            f"[General]\ncloud_last_modify_platform=windows\ndraft_create_time={int(now_us // US)}\ndraft_last_edit_time={int(now_us // US)}\n",
        )
        _atomic_write_json(
            draft_dir / "timeline_layout.json",
            {"dockItems": [{"dockIndex": 0, "ratio": 1, "timelineIds": [timeline_id], "timelineNames": ["Timeline 01"]}], "layoutOrientation": 1},
            compact=True,
        )

        ctx = {
            "draft_dir": draft_dir,
            "main_timeline_id": timeline_id,
            "draft_content": dc,
            "draft_meta": dm,
            "timelines_project": tl_proj,
        }
        return self.save_project(ctx, make_backup=False)

    def duplicate_project(self, source_project: str, new_name: str, overwrite: bool = False) -> dict[str, Any]:
        src_dir = self.resolve_project(source_project)
        dst_dir = self.get_drafts_root() / new_name
        if dst_dir.exists():
            if not overwrite:
                raise FileExistsError(f"Destination project already exists: {dst_dir}")
            shutil.rmtree(dst_dir)

        shutil.copytree(
            src_dir,
            dst_dir,
            ignore=shutil.ignore_patterns(".locked", ".mcp_backups", "*.mcp_tmp"),
        )

        ctx = self.load_project(str(dst_dir))
        new_draft_id = _uid_upper()
        now_us = _now_us()
        dm = ctx["draft_meta"]
        dm["draft_id"] = new_draft_id
        dm["draft_name"] = new_name
        dm["draft_fold_path"] = _fwd(dst_dir)
        dm["draft_root_path"] = str(dst_dir.parent)
        dm["tm_draft_create"] = now_us
        dm["tm_draft_modified"] = now_us

        return self.save_project(ctx, make_backup=False)

    def configure_canvas(
        self,
        project: str,
        width: int,
        height: int,
        fps: float | None = None,
        ratio: str = "original",
    ) -> dict[str, Any]:
        ctx = self.load_project(project)
        dc = ctx["draft_content"]
        dc["canvas_config"] = {
            "ratio": ratio,
            "width": int(width),
            "height": int(height),
            "background": None,
        }
        if fps is not None:
            dc["fps"] = float(fps)
        info = self.save_project(ctx)
        info["canvas_config"] = dc["canvas_config"]
        info["fps"] = dc["fps"]
        return info

    def clear_project_timeline(self, project: str) -> dict[str, Any]:
        ctx = self.load_project(project)
        dc = ctx["draft_content"]
        dc["tracks"] = []
        dc["materials"] = {k: [] for k in EMPTY_MATERIAL_LISTS}
        dc["duration"] = 0
        return self.save_project(ctx)

    def inspect_project(self, project: str) -> dict[str, Any]:
        ctx = self.load_project(project)
        dc = ctx["draft_content"]
        dm = ctx["draft_meta"]
        mats = dc.get("materials", {})

        mat_lookup: dict[str, dict[str, Any]] = {}
        for v in mats.get("videos", []):
            mat_lookup[v["id"]] = {"kind": v.get("type", "video"), "name": v.get("material_name", ""), "path": v.get("path", "")}
        for a in mats.get("audios", []):
            mat_lookup[a["id"]] = {"kind": "audio", "name": a.get("name", ""), "path": a.get("path", "")}
        for t in mats.get("texts", []):
            preview = ""
            try:
                preview = json.loads(t.get("content", "{}")).get("text", "")
            except Exception:
                preview = str(t.get("content", ""))
            mat_lookup[t["id"]] = {"kind": "text", "name": preview[:60], "path": t.get("font_path", "")}

        tracks_summary: list[dict[str, Any]] = []
        for idx, tr in enumerate(dc.get("tracks", [])):
            segs_summary = []
            for s in tr.get("segments", []):
                trange = s.get("target_timerange") or {}
                m_info = mat_lookup.get(s.get("material_id", ""), {})
                segs_summary.append(
                    {
                        "segment_id": s.get("id", ""),
                        "material_id": s.get("material_id", ""),
                        "kind": m_info.get("kind", "unknown"),
                        "name": m_info.get("name", ""),
                        "start_sec": round(int(trange.get("start", 0)) / US, 3),
                        "duration_sec": round(int(trange.get("duration", 0)) / US, 3),
                        "keyframes": [g.get("property_type") for g in s.get("common_keyframes", [])],
                    }
                )
            tracks_summary.append(
                {
                    "index": idx,
                    "id": tr.get("id", ""),
                    "type": tr.get("type", ""),
                    "segment_count": len(segs_summary),
                    "segments": segs_summary,
                }
            )

        return {
            "project": dm.get("draft_name", ctx["draft_dir"].name),
            "path": _fwd(ctx["draft_dir"]),
            "main_timeline_id": ctx.get("main_timeline_id"),
            "new_version": dc.get("new_version"),
            "fps": dc.get("fps"),
            "canvas_config": dc.get("canvas_config"),
            "duration_sec": round(int(dc.get("duration", 0)) / US, 3),
            "materials_counts": {k: len(v) for k, v in mats.items() if isinstance(v, list) and v},
            "tracks": tracks_summary,
            "project_locked": is_project_locked(ctx["draft_dir"]),
            "capcut_running": is_capcut_running(),
        }

    # --- Internal in-memory builders (used by both single tools and batch_build_timeline) ---

    def _add_media_in_memory(
        self,
        dc: dict[str, Any],
        file_path: str,
        *,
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
        meta = probe_media(file_path)
        if meta["media_type"] not in ("photo", "video"):
            raise ValueError(f"Expected photo or video file, got {meta['media_type']}: {file_path}")

        mats = dc["materials"]
        is_photo = meta["media_type"] == "photo"
        speed = float(speed) if speed > 0 else 1.0

        source_start_us = max(0, int(round(source_start_sec * US)))
        if is_photo:
            target_dur_us = int(round((duration_sec if duration_sec is not None else 3.0) * US))
            source_dur_us = target_dur_us
        else:
            file_dur_us = int(meta["duration_us"])
            if file_dur_us <= 0:
                raise ValueError(f"Could not determine duration of video: {file_path}")
            avail_us = max(1, file_dur_us - source_start_us)
            if duration_sec is not None:
                req_source_us = int(round(duration_sec * speed * US))
                source_dur_us = min(avail_us, req_source_us)
            else:
                source_dur_us = avail_us
            target_dur_us = max(1, int(round(source_dur_us / speed)))

        t_idx, track, layer_idx = _ensure_track(dc, "video", track_index=track_index)
        if start_sec is None:
            start_us = max(
                (int(s["target_timerange"]["start"]) + int(s["target_timerange"]["duration"]) for s in track["segments"]),
                default=0,
            )
        else:
            start_us = max(0, int(round(start_sec * US)))

        v_mat = _new_video_material(meta)
        mats["videos"].append(v_mat)

        speed_id = _uid_upper()
        placeholder_id = _uid_upper()
        canvas_id = _uid_upper()
        sound_map_id = _uid_upper()
        mat_color_id = _uid_upper()
        vocal_sep_id = _uid_upper()

        mats["speeds"].append({"id": speed_id, "type": "speed", "mode": 0, "speed": speed, "curve_speed": None})
        mats["placeholder_infos"].append(
            {"id": placeholder_id, "type": "placeholder_info", "meta_type": "none", "res_path": "", "res_text": "", "error_path": "", "error_text": ""}
        )
        if blur_background:
            mats["canvases"].append(
                {"id": canvas_id, "type": "canvas_blur", "color": "", "blur": float(blur_amount), "image": "", "album_image": "", "image_id": "", "image_name": "", "source_platform": 0, "team_id": ""}
            )
        else:
            mats["canvases"].append(
                {"id": canvas_id, "type": "canvas_color", "color": "", "blur": 0.0, "image": "", "album_image": "", "image_id": "", "image_name": "", "source_platform": 0, "team_id": ""}
            )
        mats["sound_channel_mappings"].append(
            {"id": sound_map_id, "type": "", "audio_channel_mapping": 0, "is_config_open": False}
        )
        mats["material_colors"].append(
            {"id": mat_color_id, "is_color_clip": False, "is_gradient": False, "solid_color": "", "gradient_colors": [], "gradient_percents": [], "gradient_angle": 90.0, "width": 0.0, "height": 0.0}
        )
        mats["vocal_separations"].append(
            {"id": vocal_sep_id, "type": "vocal_separation", "choice": 0, "removed_sounds": [], "time_range": None, "production_path": "", "final_algorithm": "", "enter_from": ""}
        )

        canvas_cfg = dc.get("canvas_config", {})
        cw = int(canvas_cfg.get("width", 1920))
        ch = int(canvas_cfg.get("height", 1080))
        base_scale = _compute_cover_scale(cw, ch, meta["width"], meta["height"]) if fill_mode == "cover" else 1.0
        final_scale = round(base_scale * float(scale), 6)

        extra_refs = [speed_id, placeholder_id, canvas_id, sound_map_id, mat_color_id, vocal_sep_id]
        seg = _new_base_segment(
            material_id=v_mat["id"],
            source_start_us=source_start_us,
            source_dur_us=source_dur_us,
            target_start_us=start_us,
            target_dur_us=target_dur_us,
            extra_refs=extra_refs,
            is_audio=False,
            is_text=False,
            speed=speed,
            volume=0.0 if is_photo else volume,
            scale_x=final_scale,
            scale_y=final_scale,
            pos_x=pos_x,
            pos_y=pos_y,
            rotation=rotation,
            render_index=layer_idx,
            track_render_index=t_idx,
        )
        track["segments"].append(seg)
        return {
            "segment_id": seg["id"],
            "material_id": v_mat["id"],
            "track_index": t_idx,
            "media_type": meta["media_type"],
            "start_sec": round(start_us / US, 3),
            "duration_sec": round(target_dur_us / US, 3),
            "scale": final_scale,
            "base_scale": base_scale,
            "_segment_ref": seg,
        }

    def _add_audio_in_memory(
        self,
        dc: dict[str, Any],
        file_path: str,
        *,
        start_sec: float = 0.0,
        duration_sec: float | None = None,
        source_start_sec: float = 0.0,
        track_index: int | None = None,
        volume: float = 1.0,
        fade_in_sec: float = 0.0,
        fade_out_sec: float = 0.0,
        speed: float = 1.0,
    ) -> dict[str, Any]:
        meta = probe_media(file_path)
        if meta["media_type"] != "audio":
            raise ValueError(f"Expected audio file, got {meta['media_type']}: {file_path}")

        mats = dc["materials"]
        speed = float(speed) if speed > 0 else 1.0
        file_dur_us = int(meta["duration_us"])
        if file_dur_us <= 0:
            raise ValueError(f"Could not determine audio duration: {file_path}")

        source_start_us = max(0, int(round(source_start_sec * US)))
        avail_us = max(1, file_dur_us - source_start_us)
        if duration_sec is not None:
            source_dur_us = min(avail_us, int(round(duration_sec * speed * US)))
        else:
            source_dur_us = avail_us
        target_dur_us = max(1, int(round(source_dur_us / speed)))
        start_us = max(0, int(round(start_sec * US)))

        t_idx, track, _ = _ensure_track(dc, "audio", track_index=track_index)
        a_mat = _new_audio_material(meta)
        mats["audios"].append(a_mat)

        speed_id = _uid_upper()
        placeholder_id = _uid_upper()
        beat_id = _uid_upper()
        sound_map_id = _uid_upper()
        vocal_sep_id = _uid_upper()

        mats["speeds"].append({"id": speed_id, "type": "speed", "mode": 0, "speed": speed, "curve_speed": None})
        mats["placeholder_infos"].append(
            {"id": placeholder_id, "type": "placeholder_info", "meta_type": "none", "res_path": "", "res_text": "", "error_path": "", "error_text": ""}
        )
        mats["beats"].append(
            {
                "id": beat_id,
                "type": "beats",
                "enable_ai_beats": False,
                "gear": 404,
                "gear_count": 0,
                "mode": 404,
                "user_beats": [],
                "user_delete_ai_beats": None,
                "ai_beats": {"melody_url": "", "melody_path": "", "beats_url": "", "beats_path": "", "melody_percents": [0.0], "beat_speed_infos": []},
            }
        )
        mats["sound_channel_mappings"].append(
            {"id": sound_map_id, "type": "", "audio_channel_mapping": 0, "is_config_open": False}
        )
        mats["vocal_separations"].append(
            {"id": vocal_sep_id, "type": "vocal_separation", "choice": 0, "removed_sounds": [], "time_range": None, "production_path": "", "final_algorithm": "", "enter_from": ""}
        )

        extra_refs = [speed_id, placeholder_id, beat_id, sound_map_id, vocal_sep_id]

        if fade_in_sec > 0 or fade_out_sec > 0:
            fi_us = min(int(round(max(0.0, fade_in_sec) * US)), target_dur_us // 2)
            fo_us = min(int(round(max(0.0, fade_out_sec) * US)), target_dur_us // 2)
            fade_id = _uid_upper()
            mats["audio_fades"].append(
                {
                    "id": fade_id,
                    "type": "audio_fade",
                    "fade_in_duration": fi_us,
                    "fade_out_duration": fo_us,
                    "fade_type": 0,
                }
            )
            extra_refs.append(fade_id)

        seg = _new_base_segment(
            material_id=a_mat["id"],
            source_start_us=source_start_us,
            source_dur_us=source_dur_us,
            target_start_us=start_us,
            target_dur_us=target_dur_us,
            extra_refs=extra_refs,
            is_audio=True,
            is_text=False,
            speed=speed,
            volume=volume,
            render_index=0,
            track_render_index=t_idx,
        )
        track["segments"].append(seg)
        return {
            "segment_id": seg["id"],
            "material_id": a_mat["id"],
            "track_index": t_idx,
            "media_type": "audio",
            "start_sec": round(start_us / US, 3),
            "duration_sec": round(target_dur_us / US, 3),
            "_segment_ref": seg,
        }

    def _add_text_in_memory(
        self,
        dc: dict[str, Any],
        text: str,
        *,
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
        mats = dc["materials"]
        t_idx, track, _ = _ensure_track(dc, "text", track_index=track_index)
        start_us = max(0, int(round(start_sec * US)))
        dur_us = max(1, int(round(duration_sec * US)))

        resolved_font = _fwd(font_path) if font_path else _find_default_font()
        rgb = _parse_hex_color(color_hex)

        style_obj: dict[str, Any] = {
            "fill": {
                "alpha": 1.0,
                "content": {
                    "render_type": "solid",
                    "solid": {"alpha": 1.0, "color": rgb},
                },
            },
            "font": {"id": "", "path": resolved_font},
            "range": [0, len(text)],
            "size": float(font_size),
            "bold": bool(bold),
            "italic": bool(italic),
        }
        if stroke_color_hex:
            s_rgb = _parse_hex_color(stroke_color_hex)
            style_obj["strokes"] = [
                {
                    "content": {"solid": {"alpha": 1.0, "color": s_rgb}},
                    "width": float(stroke_width),
                }
            ]

        content_json = json.dumps({"text": text, "styles": [style_obj]}, ensure_ascii=False)
        text_mat_id = _uid_upper()
        text_mat = {
            "id": text_mat_id,
            "type": "text",
            "content": content_json,
            "alignment": int(alignment),
            "font_size": float(font_size),
            "font_path": resolved_font,
            "font_name": "",
            "font_id": "",
            "font_resource_id": "",
            "font_source_platform": 0,
            "font_title": "none",
            "text_color": color_hex,
            "text_alpha": 1.0,
            "global_alpha": 1.0,
            "letter_spacing": 0.0,
            "line_spacing": 0.02,
            "line_feed": 1,
            "line_max_width": 0.82,
            "border_alpha": 1.0 if stroke_color_hex else 0.0,
            "border_color": stroke_color_hex or "",
            "border_width": float(stroke_width) if stroke_color_hex else 0.0,
            "background_alpha": 0.0,
            "background_color": "",
            "background_fill": "",
            "background_height": 0.14,
            "background_width": 0.14,
            "background_horizontal_offset": 0.0,
            "background_vertical_offset": 0.0,
            "background_round_radius": 0.0,
            "background_style": 0,
            "has_shadow": False,
            "shadow_alpha": 0.9,
            "shadow_angle": -45.0,
            "shadow_color": "",
            "shadow_distance": 5.0,
            "shadow_point": {"x": 0.6363961030678928, "y": -0.6363961030678928},
            "shadow_smoothing": 0.45,
            "bold_width": 0.008 if bold else 0.0,
            "italic_degree": 10 if italic else 0,
            "underline": False,
            "underline_offset": 0.22,
            "underline_width": 0.05,
            "check_flag": 7,
            "typesetting": 0,
            "language": "",
            "text_to_audio_ids": [],
            "use_effect_default_color": True,
            "is_rich_text": False,
            "force_apply_line_max_width": False,
            "group_id": "",
            "layer_weight": 1,
            "combo_info": {"text_templates": []},
        }
        mats["texts"].append(text_mat)

        seg = _new_base_segment(
            material_id=text_mat_id,
            source_start_us=0,
            source_dur_us=dur_us,
            target_start_us=start_us,
            target_dur_us=dur_us,
            extra_refs=[],
            is_audio=False,
            is_text=True,
            pos_x=pos_x,
            pos_y=pos_y,
            render_index=14000,
            track_render_index=t_idx,
        )
        if fade_in_sec > 0 or fade_out_sec > 0:
            self._apply_fade_in_memory(seg, fade_in_sec, fade_out_sec)
        track["segments"].append(seg)
        return {
            "segment_id": seg["id"],
            "material_id": text_mat_id,
            "track_index": t_idx,
            "media_type": "text",
            "start_sec": round(start_us / US, 3),
            "duration_sec": round(dur_us / US, 3),
            "_segment_ref": seg,
        }

    def _apply_fade_in_memory(self, seg: dict[str, Any], fade_in_sec: float, fade_out_sec: float) -> None:
        dur_us = int(seg["target_timerange"]["duration"])
        fi_us = min(int(round(max(0.0, fade_in_sec) * US)), dur_us // 2)
        fo_us = min(int(round(max(0.0, fade_out_sec) * US)), dur_us // 2)
        pts: list[tuple[int, float]] = []
        if fi_us > 0:
            pts.append((0, 0.0))
            pts.append((fi_us, 1.0))
        else:
            pts.append((0, 1.0))
        if fo_us > 0:
            pts.append((dur_us - fo_us, 1.0))
            pts.append((dur_us, 0.0))
        else:
            pts.append((dur_us, 1.0))
        # Deduplicate identical timestamps keeping the last value.
        dedup: dict[int, float] = {}
        for t, v in pts:
            dedup[t] = v
        _set_segment_keyframes(seg, "KFTypeAlpha", sorted(dedup.items()))

    def _apply_ken_burns_in_memory(
        self,
        seg: dict[str, Any],
        start_scale: float = 1.0,
        end_scale: float = 1.12,
        start_x: float = 0.0,
        end_x: float = 0.0,
        start_y: float = 0.0,
        end_y: float = 0.0,
    ) -> None:
        dur_us = int(seg["target_timerange"]["duration"])
        _set_segment_keyframes(seg, "KFTypeScaleX", [(0, float(start_scale)), (dur_us, float(end_scale))])
        _set_segment_keyframes(seg, "KFTypeScaleY", [(0, float(start_scale)), (dur_us, float(end_scale))])
        if start_x != 0.0 or end_x != 0.0:
            _set_segment_keyframes(seg, "KFTypePositionX", [(0, float(start_x)), (dur_us, float(end_x))])
        if start_y != 0.0 or end_y != 0.0:
            _set_segment_keyframes(seg, "KFTypePositionY", [(0, float(start_y)), (dur_us, float(end_y))])

    def _apply_transition_in_memory(
        self,
        dc: dict[str, Any],
        seg: dict[str, Any],
        duration_sec: float = 0.5,
        transition_name: str = "mix",
    ) -> str:
        spec = resolve_effect_spec(self.root_meta_path, "transition", transition_name or "mix")
        trans_id = _uid_upper()
        trans_obj = {
            "id": trans_id,
            "type": "transition",
            "name": spec["name"],
            "effect_id": spec["effect_id"],
            "resource_id": spec["resource_id"],
            "category_id": spec.get("category_id", "34555"),
            "category_name": spec.get("category_name", "Basic"),
            "duration": max(100_000, int(round(duration_sec * US))),
            "is_overlap": bool(spec.get("is_overlap", True)),
            "platform": "all",
            "path": spec.get("local_path", ""),
            "request_id": "",
        }
        dc["materials"]["transitions"].append(trans_obj)
        seg.setdefault("extra_material_refs", []).append(trans_id)
        return trans_id

    def _apply_animation_in_memory(
        self,
        dc: dict[str, Any],
        seg: dict[str, Any],
        animation_name_or_id: str,
        *,
        kind: str | None = None,
        duration_sec: float = 0.5,
    ) -> dict[str, Any]:
        spec = resolve_effect_spec(self.root_meta_path, "animation", animation_name_or_id)
        anim_kind = (kind or spec.get("anim_type") or "in").strip().lower()
        panel_map = {"in": "intro", "out": "outro", "group": "combo"}
        panel = spec.get("panel") or panel_map.get(anim_kind, "intro")
        dur_us = max(100_000, int(round(duration_sec * US)))
        seg_dur_us = int(seg["target_timerange"]["duration"])
        dur_us = min(dur_us, seg_dur_us)

        anim_start_us = (seg_dur_us - dur_us) if anim_kind == "out" else 0
        anim_entry = {
            "id": spec["effect_id"],
            "resource_id": spec["resource_id"],
            "type": anim_kind,
            "panel": panel,
            "name": spec["name"],
            "category_id": spec.get("category_id", anim_kind),
            "category_name": spec.get("category_name", anim_kind.title()),
            "start": anim_start_us,
            "duration": dur_us,
            "path": spec.get("local_path", ""),
            "platform": "all",
            "request_id": "",
            "material_type": "video",
            "anim_adjust_params": None,
        }

        # Reuse existing material_animations container on this segment if present, else create one.
        mats = dc["materials"]
        ma_by_id = {m["id"]: m for m in mats.get("material_animations", [])}
        container = None
        for ref in seg.get("extra_material_refs", []):
            if ref in ma_by_id:
                container = ma_by_id[ref]
                break
        if container is None:
            container_id = _uid_upper()
            container = {
                "id": container_id,
                "type": "sticker_animation",
                "animations": [],
                "multi_language_current": "none",
            }
            mats.setdefault("material_animations", []).append(container)
            seg.setdefault("extra_material_refs", []).append(container_id)

        # Replace any existing animation of the same kind (in/out/group)
        container["animations"] = [
            a for a in container.get("animations", []) if a.get("type") != anim_kind
        ]
        container["animations"].append(anim_entry)
        return {
            "container_id": container["id"],
            "animation_name": spec["name"],
            "effect_id": spec["effect_id"],
            "kind": anim_kind,
            "duration_sec": round(dur_us / US, 3),
            "is_cached_locally": spec.get("is_cached_locally", False),
        }

    def _add_video_effect_in_memory(
        self,
        dc: dict[str, Any],
        effect_name_or_id: str,
        *,
        start_sec: float,
        duration_sec: float,
        track_index: int | None = None,
        adjust_params: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        spec = resolve_effect_spec(self.root_meta_path, "video_effect", effect_name_or_id)
        t_idx, track, layer_idx = _ensure_track(dc, "effect", track_index=track_index)
        start_us = max(0, int(round(start_sec * US)))
        dur_us = max(100_000, int(round(duration_sec * US)))

        # Merge default adjust_params with caller overrides
        params_list = copy.deepcopy(spec.get("adjust_params") or [])
        if adjust_params:
            by_name = {p["name"]: p for p in params_list if isinstance(p, dict) and "name" in p}
            for k, val in adjust_params.items():
                if k in by_name:
                    by_name[k]["value"] = float(val)
                else:
                    params_list.append({"name": k, "value": float(val), "default_value": float(val)})

        ve_id = _uid_upper()
        ve_mat = {
            "id": ve_id,
            "effect_id": spec["effect_id"],
            "resource_id": spec["resource_id"],
            "name": spec["name"],
            "type": "video_effect",
            "sub_type": 0,
            "bind_segment_id": "",
            "transparent_params": "",
            "path": spec.get("local_path", ""),
            "value": 1.0,
            "category_id": spec.get("category_id", ""),
            "category_name": spec.get("category_name", ""),
            "platform": "all",
            "apply_target_type": 2,
            "source_platform": 1,
            "version": "",
            "item_effect_type": 0,
            "adjust_params": params_list,
            "time_range": None,
            "formula_id": "",
            "apply_time_range": None,
            "render_index": 0,
            "track_render_index": 0,
            "common_keyframes": [],
            "request_id": "",
            "algorithm_artifact_path": "",
            "disable_effect_faces": [],
            "covering_relation_change": 0,
            "enable_mask": True,
            "effect_mask": [],
            "enable_video_mask_stroke": True,
            "enable_video_mask_shadow": True,
            "aigc_current_artifact_path": "",
            "aigc_current_artifact_cnt": 0,
            "aigc_current_artifact_freeze_time": -1,
            "aigc_current_artifact_freeze_progress": 0.0,
            "sdk_extra": "",
        }
        dc["materials"].setdefault("video_effects", []).append(ve_mat)

        seg = _new_base_segment(
            material_id=ve_id,
            source_start_us=0,
            source_dur_us=dur_us,
            target_start_us=start_us,
            target_dur_us=dur_us,
            extra_refs=[],
            is_audio=True,  # clip=None, uniform_scale=None, hdr_settings=None (matches 1127 effect seg)
            is_text=False,
            render_index=11001 + layer_idx,
            track_render_index=t_idx,
        )
        seg["source_timerange"] = None
        track["segments"].append(seg)
        return {
            "segment_id": seg["id"],
            "material_id": ve_id,
            "track_index": t_idx,
            "effect_name": spec["name"],
            "effect_id": spec["effect_id"],
            "start_sec": round(start_us / US, 3),
            "duration_sec": round(dur_us / US, 3),
            "is_cached_locally": spec.get("is_cached_locally", False),
        }

    def _add_color_adjust_in_memory(
        self,
        dc: dict[str, Any],
        *,
        start_sec: float = 0.0,
        duration_sec: float | None = None,
        track_index: int | None = None,
        params: dict[str, float],
    ) -> dict[str, Any]:
        dab = find_default_adjust_bundle_dir()
        t_idx, track, layer_idx = _ensure_track(dc, "adjust", track_index=track_index)
        start_us = max(0, int(round(start_sec * US)))
        if duration_sec is None:
            proj_dur = int(dc.get("duration", 0))
            dur_us = max(1_000_000, proj_dur - start_us) if proj_dur > start_us else 5_000_000
        else:
            dur_us = max(100_000, int(round(duration_sec * US)))

        effect_ids: list[str] = []
        applied: dict[str, float] = {}
        effects_list = dc["materials"].setdefault("effects", [])

        for key, val in params.items():
            fval = float(val)
            if abs(fval) < 1e-6:
                continue
            if key not in ADJUST_BUNDLE_MAP:
                raise ValueError(f"Unsupported color adjust param '{key}'. Valid: {sorted(ADJUST_BUNDLE_MAP.keys())}")
            bundle_sub, eff_type = ADJUST_BUNDLE_MAP[key]
            bpath = _fwd(dab / bundle_sub) if (dab and (dab / bundle_sub).is_dir()) else ""
            eid = _uid_upper()
            effects_list.append(
                {
                    "id": eid,
                    "type": eff_type,
                    "name": key,
                    "value": fval,
                    "path": bpath,
                    "effect_id": "",
                    "resource_id": "",
                    "category_id": "",
                    "category_name": "adjust",
                    "platform": "all",
                    "source_platform": 0,
                    "request_id": "",
                    "apply_target_type": 2,
                    "enable_skin_tone_correction": False,
                    "sub_type": 0,
                    "version": "",
                }
            )
            effect_ids.append(eid)
            applied[key] = fval

        if not effect_ids:
            raise ValueError("At least one non-zero color adjustment parameter must be specified.")

        main_mat_id = effect_ids[0]
        extra_refs = effect_ids[1:]
        seg = _new_base_segment(
            material_id=main_mat_id,
            source_start_us=0,
            source_dur_us=dur_us,
            target_start_us=start_us,
            target_dur_us=dur_us,
            extra_refs=extra_refs,
            is_audio=True,
            is_text=False,
            render_index=13001 + layer_idx,
            track_render_index=t_idx,
        )
        seg["source_timerange"] = None
        seg["enable_adjust"] = True
        track["segments"].append(seg)
        return {
            "segment_id": seg["id"],
            "material_ids": effect_ids,
            "track_index": t_idx,
            "start_sec": round(start_us / US, 3),
            "duration_sec": round(dur_us / US, 3),
            "applied_params": applied,
        }

    # --- Public atomic mutating operations ---

    def add_media_clip(self, project: str, file_path: str, **kwargs: Any) -> dict[str, Any]:
        ctx = self.load_project(project)
        res = self._add_media_in_memory(ctx["draft_content"], file_path, **kwargs)
        res.pop("_segment_ref", None)
        res["project_state"] = self.save_project(ctx)
        return res

    def add_audio_clip(self, project: str, file_path: str, **kwargs: Any) -> dict[str, Any]:
        ctx = self.load_project(project)
        res = self._add_audio_in_memory(ctx["draft_content"], file_path, **kwargs)
        res.pop("_segment_ref", None)
        res["project_state"] = self.save_project(ctx)
        return res

    def add_text_overlay(self, project: str, text: str, **kwargs: Any) -> dict[str, Any]:
        ctx = self.load_project(project)
        res = self._add_text_in_memory(ctx["draft_content"], text, **kwargs)
        res.pop("_segment_ref", None)
        res["project_state"] = self.save_project(ctx)
        return res

    def add_keyframes(
        self,
        project: str,
        segment_id: str,
        property_type: str,
        points: list[dict[str, float]],
    ) -> dict[str, Any]:
        props = PROPERTY_ALIASES.get(property_type)
        if not props:
            raise ValueError(f"Unsupported keyframe property '{property_type}'. Valid: {sorted(PROPERTY_ALIASES.keys())}")
        ctx = self.load_project(project)
        _, _, _, seg = _find_segment(ctx["draft_content"], segment_id)
        parsed = [(int(round(float(p["time_sec"]) * US)), float(p["value"])) for p in points]
        for prop in props:
            _set_segment_keyframes(seg, prop, parsed)
        state = self.save_project(ctx)
        return {"segment_id": segment_id, "properties_updated": props, "point_count": len(parsed), "project_state": state}

    def add_ken_burns(
        self,
        project: str,
        segment_id: str,
        start_scale: float = 1.0,
        end_scale: float = 1.12,
        start_x: float = 0.0,
        end_x: float = 0.0,
        start_y: float = 0.0,
        end_y: float = 0.0,
    ) -> dict[str, Any]:
        ctx = self.load_project(project)
        _, _, _, seg = _find_segment(ctx["draft_content"], segment_id)
        self._apply_ken_burns_in_memory(seg, start_scale, end_scale, start_x, end_x, start_y, end_y)
        state = self.save_project(ctx)
        return {"segment_id": segment_id, "start_scale": start_scale, "end_scale": end_scale, "project_state": state}

    def add_fade(
        self,
        project: str,
        segment_id: str,
        fade_in_sec: float = 0.0,
        fade_out_sec: float = 0.0,
    ) -> dict[str, Any]:
        ctx = self.load_project(project)
        _, _, _, seg = _find_segment(ctx["draft_content"], segment_id)
        self._apply_fade_in_memory(seg, fade_in_sec, fade_out_sec)
        state = self.save_project(ctx)
        return {"segment_id": segment_id, "fade_in_sec": fade_in_sec, "fade_out_sec": fade_out_sec, "project_state": state}

    def list_cached_effects(
        self,
        kind: str = "all",
        query: str = "",
        free_only: bool = False,
        limit: int = 100,
        include_unnamed_cache: bool = False,
    ) -> dict[str, Any]:
        return list_catalog(
            self.root_meta_path,
            kind=kind,
            query=query,
            free_only=free_only,
            limit=limit,
            include_unnamed_cache=include_unnamed_cache,
        )

    def add_filter(
        self,
        project: str,
        filter_name_or_id: str,
        intensity: float = 0.5,
        start_sec: float = 0.0,
        duration_sec: float | None = None,
        segment_id: str | None = None,
        track_index: int | None = None,
    ) -> dict[str, Any]:
        """Apply a CapCut cloud filter globally on a filter track or directly to a segment."""
        spec = resolve_effect_spec(self.root_meta_path, "filter", filter_name_or_id)
        ctx = self.load_project(project)
        dc = ctx["draft_content"]

        val = max(0.0, min(1.0, float(intensity)))
        fid = _uid_upper()
        filter_mat = {
            "id": fid,
            "type": "filter",
            "name": spec["name"],
            "effect_id": spec["effect_id"],
            "resource_id": spec["resource_id"],
            "category_id": spec.get("category_id", ""),
            "category_name": spec.get("category_name", "filter"),
            "value": val,
            "path": spec.get("local_path", ""),
            "platform": "all",
            "source_platform": 1,
            "request_id": "",
            "apply_target_type": 0 if segment_id else 2,
            "enable_skin_tone_correction": False,
            "sub_type": 0,
            "version": "",
        }
        dc["materials"].setdefault("effects", []).append(filter_mat)

        if segment_id:
            _, _, _, seg = _find_segment(dc, segment_id)
            seg.setdefault("extra_material_refs", []).append(fid)
            seg["enable_lut"] = True
            state = self.save_project(ctx)
            return {
                "filter_id": fid,
                "filter_name": spec["name"],
                "effect_id": spec["effect_id"],
                "is_vip": spec.get("is_vip", False),
                "intensity": val,
                "segment_id": segment_id,
                "project_state": state,
            }

        t_idx, track, layer_idx = _ensure_track(dc, "filter", track_index=track_index)
        start_us = max(0, int(round(start_sec * US)))
        if duration_sec is None:
            proj_dur = int(dc.get("duration", 0))
            dur_us = max(1_000_000, proj_dur - start_us) if proj_dur > start_us else 5_000_000
        else:
            dur_us = max(100_000, int(round(duration_sec * US)))

        seg = _new_base_segment(
            material_id=fid,
            source_start_us=0,
            source_dur_us=dur_us,
            target_start_us=start_us,
            target_dur_us=dur_us,
            extra_refs=[],
            is_audio=True,
            is_text=False,
            render_index=12001 + layer_idx,
            track_render_index=t_idx,
        )
        seg["source_timerange"] = None
        seg["enable_lut"] = True
        track["segments"].append(seg)
        state = self.save_project(ctx)
        return {
            "segment_id": seg["id"],
            "filter_id": fid,
            "filter_name": spec["name"],
            "effect_id": spec["effect_id"],
            "is_vip": spec.get("is_vip", False),
            "intensity": val,
            "track_index": t_idx,
            "start_sec": round(start_us / US, 3),
            "duration_sec": round(dur_us / US, 3),
            "project_state": state,
        }

    def add_animation(
        self,
        project: str,
        segment_id: str,
        animation_name_or_id: str,
        kind: str | None = None,
        duration_sec: float = 0.5,
    ) -> dict[str, Any]:
        ctx = self.load_project(project)
        _, _, _, seg = _find_segment(ctx["draft_content"], segment_id)
        info = self._apply_animation_in_memory(
            ctx["draft_content"],
            seg,
            animation_name_or_id,
            kind=kind,
            duration_sec=duration_sec,
        )
        info["segment_id"] = segment_id
        info["project_state"] = self.save_project(ctx)
        return info

    def add_video_effect(
        self,
        project: str,
        effect_name_or_id: str,
        start_sec: float,
        duration_sec: float,
        track_index: int | None = None,
        adjust_params: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        ctx = self.load_project(project)
        info = self._add_video_effect_in_memory(
            ctx["draft_content"],
            effect_name_or_id,
            start_sec=start_sec,
            duration_sec=duration_sec,
            track_index=track_index,
            adjust_params=adjust_params,
        )
        info["project_state"] = self.save_project(ctx)
        return info

    def add_color_adjust(
        self,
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
        ctx = self.load_project(project)
        params = {
            "temperature": temperature,
            "brightness": brightness,
            "contrast": contrast,
            "saturation": saturation,
            "vignette": vignette,
            "fade": fade,
            "sharpen": sharpen,
            "grain": grain,
            "highlight": highlight,
            "shadow": shadow,
        }
        info = self._add_color_adjust_in_memory(
            ctx["draft_content"],
            start_sec=start_sec,
            duration_sec=duration_sec,
            track_index=track_index,
            params=params,
        )
        info["project_state"] = self.save_project(ctx)
        return info

    def add_transition(
        self,
        project: str,
        segment_id: str,
        duration_sec: float = 0.5,
        transition_name: str = "mix",
    ) -> dict[str, Any]:
        ctx = self.load_project(project)
        _, _, _, seg = _find_segment(ctx["draft_content"], segment_id)
        tid = self._apply_transition_in_memory(ctx["draft_content"], seg, duration_sec, transition_name)
        state = self.save_project(ctx)
        return {"segment_id": segment_id, "transition_id": tid, "transition_name": transition_name, "project_state": state}

    def update_segment(
        self,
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
        ctx = self.load_project(project)
        _, _, _, seg = _find_segment(ctx["draft_content"], segment_id)
        if start_sec is not None:
            seg["target_timerange"]["start"] = max(0, int(round(start_sec * US)))
        if duration_sec is not None:
            new_dur = max(1, int(round(duration_sec * US)))
            seg["target_timerange"]["duration"] = new_dur
            if seg.get("source_timerange") is not None:
                seg["source_timerange"]["duration"] = int(round(new_dur * float(seg.get("speed", 1.0))))
        if source_start_sec is not None and seg.get("source_timerange") is not None:
            seg["source_timerange"]["start"] = max(0, int(round(source_start_sec * US)))
        if volume is not None:
            seg["volume"] = float(volume)
            if volume > 0:
                seg["last_nonzero_volume"] = float(volume)
        if seg.get("clip") is not None:
            if scale is not None:
                seg["clip"]["scale"] = {"x": float(scale), "y": float(scale)}
            if pos_x is not None:
                seg["clip"]["transform"]["x"] = float(pos_x)
            if pos_y is not None:
                seg["clip"]["transform"]["y"] = float(pos_y)
            if rotation is not None:
                seg["clip"]["rotation"] = float(rotation)
            if alpha is not None:
                seg["clip"]["alpha"] = float(alpha)
        state = self.save_project(ctx)
        return {"segment_id": segment_id, "updated": True, "project_state": state}

    def delete_segment(self, project: str, segment_id: str) -> dict[str, Any]:
        ctx = self.load_project(project)
        dc = ctx["draft_content"]
        _, tr, si, seg = _find_segment(dc, segment_id)
        tr["segments"].pop(si)

        # Garbage-collect unreferenced materials.
        referenced: set[str] = set()
        for t in dc.get("tracks", []):
            for s in t.get("segments", []):
                if s.get("material_id"):
                    referenced.add(s["material_id"])
                for r in s.get("extra_material_refs", []):
                    referenced.add(r)

        removed_mats = 0
        for k, v in dc.get("materials", {}).items():
            if isinstance(v, list) and v:
                before = len(v)
                v[:] = [m for m in v if not isinstance(m, dict) or m.get("id") in referenced]
                removed_mats += before - len(v)

        state = self.save_project(ctx)
        return {"deleted_segment_id": segment_id, "removed_materials": removed_mats, "project_state": state}

    def batch_build_timeline(self, project: str, spec: dict[str, Any]) -> dict[str, Any]:
        """Atomically assemble a full timeline from a declarative spec dictionary."""
        ctx = self.load_project(project)
        dc = ctx["draft_content"]

        if spec.get("clear_existing", False):
            dc["tracks"] = []
            dc["materials"] = {k: [] for k in EMPTY_MATERIAL_LISTS}
            dc["duration"] = 0

        canvas = spec.get("canvas")
        if canvas:
            dc["canvas_config"] = {
                "ratio": canvas.get("ratio", "original"),
                "width": int(canvas.get("width", 1920)),
                "height": int(canvas.get("height", 1080)),
                "background": None,
            }
            if canvas.get("fps") is not None:
                dc["fps"] = float(canvas["fps"])

        created_media: list[dict[str, Any]] = []
        created_audio: list[dict[str, Any]] = []
        created_texts: list[dict[str, Any]] = []

        for clip in spec.get("clips", []):
            res = self._add_media_in_memory(
                dc,
                clip["file_path"],
                start_sec=clip.get("start_sec"),
                duration_sec=clip.get("duration_sec"),
                source_start_sec=float(clip.get("source_start_sec", 0.0)),
                track_index=clip.get("track_index"),
                fill_mode=clip.get("fill_mode", "fit"),
                blur_background=bool(clip.get("blur_background", False)),
                blur_amount=float(clip.get("blur_amount", 0.625)),
                speed=float(clip.get("speed", 1.0)),
                volume=float(clip.get("volume", 1.0)),
                scale=float(clip.get("scale", 1.0)),
                pos_x=float(clip.get("pos_x", 0.0)),
                pos_y=float(clip.get("pos_y", 0.0)),
                rotation=float(clip.get("rotation", 0.0)),
            )
            seg_ref = res.pop("_segment_ref")
            base_scale = float(res.get("base_scale", 1.0))

            kb = clip.get("ken_burns")
            if kb:
                s0 = float(kb.get("start_scale", 1.0)) * base_scale
                s1 = float(kb.get("end_scale", 1.12)) * base_scale
                self._apply_ken_burns_in_memory(
                    seg_ref,
                    start_scale=s0,
                    end_scale=s1,
                    start_x=float(kb.get("start_x", 0.0)),
                    end_x=float(kb.get("end_x", 0.0)),
                    start_y=float(kb.get("start_y", 0.0)),
                    end_y=float(kb.get("end_y", 0.0)),
                )

            fi = float(clip.get("fade_in_sec", 0.0))
            fo = float(clip.get("fade_out_sec", 0.0))
            if fi > 0 or fo > 0:
                self._apply_fade_in_memory(seg_ref, fi, fo)

            tr_spec = clip.get("transition")
            if tr_spec:
                self._apply_transition_in_memory(
                    dc,
                    seg_ref,
                    duration_sec=float(tr_spec.get("duration_sec", 0.5)),
                    transition_name=str(tr_spec.get("name", "mix")),
                )

            custom_kfs = clip.get("keyframes")
            if custom_kfs:
                for prop_alias, pts_list in custom_kfs.items():
                    props = PROPERTY_ALIASES.get(prop_alias)
                    if not props:
                        raise ValueError(f"Unsupported keyframe property '{prop_alias}'")
                    parsed = [
                        (int(round(float(p["time_sec"]) * US)), float(p["value"]))
                        for p in pts_list
                    ]
                    for prop in props:
                        _set_segment_keyframes(seg_ref, prop, parsed)

            created_media.append(res)

        for audio in spec.get("audio_clips", []):
            res = self._add_audio_in_memory(
                dc,
                audio["file_path"],
                start_sec=float(audio.get("start_sec", 0.0)),
                duration_sec=audio.get("duration_sec"),
                source_start_sec=float(audio.get("source_start_sec", 0.0)),
                track_index=audio.get("track_index"),
                volume=float(audio.get("volume", 1.0)),
                fade_in_sec=float(audio.get("fade_in_sec", 0.0)),
                fade_out_sec=float(audio.get("fade_out_sec", 0.0)),
                speed=float(audio.get("speed", 1.0)),
            )
            seg_ref = res.pop("_segment_ref")
            vol_kfs = audio.get("volume_keyframes")
            if vol_kfs:
                parsed = [
                    (int(round(float(p["time_sec"]) * US)), float(p["value"]))
                    for p in vol_kfs
                ]
                _set_segment_keyframes(seg_ref, "KFTypeVolume", parsed)
            created_audio.append(res)

        for txt in spec.get("texts", []):
            res = self._add_text_in_memory(
                dc,
                txt["text"],
                start_sec=float(txt.get("start_sec", 0.0)),
                duration_sec=float(txt.get("duration_sec", 3.0)),
                track_index=txt.get("track_index"),
                font_size=float(txt.get("font_size", 8.0)),
                color_hex=str(txt.get("color_hex", "#FFFFFF")),
                stroke_color_hex=txt.get("stroke_color_hex", "#000000"),
                stroke_width=float(txt.get("stroke_width", 0.08)),
                pos_x=float(txt.get("pos_x", 0.0)),
                pos_y=float(txt.get("pos_y", 0.0)),
                bold=bool(txt.get("bold", False)),
                italic=bool(txt.get("italic", False)),
                alignment=int(txt.get("alignment", 1)),
                fade_in_sec=float(txt.get("fade_in_sec", 0.0)),
                fade_out_sec=float(txt.get("fade_out_sec", 0.0)),
                font_path=txt.get("font_path"),
            )
            res.pop("_segment_ref", None)
            created_texts.append(res)

        state = self.save_project(ctx)
        return {
            "project_state": state,
            "media_added": len(created_media),
            "audio_added": len(created_audio),
            "texts_added": len(created_texts),
            "clips": created_media,
            "audio_clips": created_audio,
            "texts": created_texts,
        }
