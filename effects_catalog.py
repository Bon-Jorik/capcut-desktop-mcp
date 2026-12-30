"""CapCut 10.1 native effect, transition, animation, and adjust bundle catalog.

Combines:
  1. Built-in curated CapCut presets (transitions, intro/outro/combo animations).
  2. Automatic discovery of locally downloaded bundles in
     `%LOCALAPPDATA%\\CapCut\\User Data\\Cache\\effect\\<effect_id>\\<hash>`.
  3. Automatic learning of named effects/animations/transitions from existing
     CapCut projects listed in `root_meta_info.json`.
  4. Local `DefaultAdjustBundle` path discovery for native color adjustments.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _fwd(p: str | Path) -> str:
    return str(p).replace("\\", "/")


def find_cache_effect_dir() -> Path | None:
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return None
    p = Path(local) / "CapCut" / "User Data" / "Cache" / "effect"
    return p if p.is_dir() else None


def find_default_adjust_bundle_dir() -> Path | None:
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return None
    apps = Path(local) / "CapCut" / "Apps"
    if not apps.is_dir():
        return None
    candidates = sorted(apps.glob("*/Resources/DefaultAdjustBundle"), reverse=True)
    return candidates[0] if candidates else None


def resolve_cached_effect_path(effect_id: str) -> str:
    """Return forward-slash path to the downloaded bundle folder if cached locally."""
    if not effect_id:
        return ""
    cdir = find_cache_effect_dir()
    if not cdir:
        return ""
    edir = cdir / str(effect_id)
    if not edir.is_dir():
        return ""
    # Pick the non-_tmp hash subdirectory if present, else the effect_id folder itself.
    subdirs = [d for d in sorted(edir.iterdir()) if d.is_dir() and not d.name.endswith("_tmp")]
    return _fwd(subdirs[0]) if subdirs else _fwd(edir)


# Curated standard CapCut transition presets (effect_id / resource_id)
BUILTIN_TRANSITIONS: dict[str, dict[str, Any]] = {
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
    "black_fade": {
        "name": "Black Fade",
        "effect_id": "6724845907847713294",
        "resource_id": "6724845907847713294",
        "category_id": "34555",
        "category_name": "Basic",
        "is_overlap": False,
    },
    "white_flash": {
        "name": "White Flash",
        "effect_id": "6724845821830926861",
        "resource_id": "6724845821830926861",
        "category_id": "34555",
        "category_name": "Basic",
        "is_overlap": False,
    },
    "pull_in": {
        "name": "Pull In",
        "effect_id": "6807706875567018509",
        "resource_id": "6807706875567018509",
        "category_id": "34556",
        "category_name": "Camera",
        "is_overlap": True,
    },
    "zoom_in": {
        "name": "Zoom In",
        "effect_id": "6724845507945959944",
        "resource_id": "6724845507945959944",
        "category_id": "34556",
        "category_name": "Camera",
        "is_overlap": True,
    },
    "zoom_out": {
        "name": "Zoom Out",
        "effect_id": "6724845616142225928",
        "resource_id": "6724845616142225928",
        "category_id": "34556",
        "category_name": "Camera",
        "is_overlap": True,
    },
    "glare": {
        "name": "Glare",
        "effect_id": "6807707443740021261",
        "resource_id": "6807707443740021261",
        "category_id": "34557",
        "category_name": "Light",
        "is_overlap": True,
    },
    "light_leak": {
        "name": "Light Leak",
        "effect_id": "6914875866755449358",
        "resource_id": "6914875866755449358",
        "category_id": "34557",
        "category_name": "Light",
        "is_overlap": True,
    },
}

# Curated standard CapCut clip animations (in / out / group)
BUILTIN_ANIMATIONS: dict[str, dict[str, Any]] = {
    "fade_in": {
        "name": "Fade In",
        "kind": "in",
        "panel": "intro",
        "effect_id": "6798320778182922760",
        "resource_id": "6798320778182922760",
        "category_id": "in",
        "category_name": "In",
    },
    "fade_out": {
        "name": "Fade Out",
        "kind": "out",
        "panel": "outro",
        "effect_id": "6798321107960074765",
        "resource_id": "6798321107960074765",
        "category_id": "out",
        "category_name": "Out",
    },
    "zoom_in": {
        "name": "Zoom 1",
        "kind": "in",
        "panel": "intro",
        "effect_id": "6798332584276267527",
        "resource_id": "6798332584276267527",
        "category_id": "in",
        "category_name": "In",
    },
    "zoom_out": {
        "name": "Zoom Out",
        "kind": "out",
        "panel": "outro",
        "effect_id": "6798332735174742542",
        "resource_id": "6798332735174742542",
        "category_id": "out",
        "category_name": "Out",
    },
    "slide_up": {
        "name": "Slide Up",
        "kind": "in",
        "panel": "intro",
        "effect_id": "6798321899991470600",
        "resource_id": "6798321899991470600",
        "category_id": "in",
        "category_name": "In",
    },
    "slide_down": {
        "name": "Slide Down",
        "kind": "in",
        "panel": "intro",
        "effect_id": "6798322003083285000",
        "resource_id": "6798322003083285000",
        "category_id": "in",
        "category_name": "In",
    },
    "slide_left": {
        "name": "Slide Left",
        "kind": "in",
        "panel": "intro",
        "effect_id": "6798322101188055566",
        "resource_id": "6798322101188055566",
        "category_id": "in",
        "category_name": "In",
    },
    "slide_right": {
        "name": "Slide Right",
        "kind": "in",
        "panel": "intro",
        "effect_id": "6798322197074055693",
        "resource_id": "6798322197074055693",
        "category_id": "in",
        "category_name": "In",
    },
    "pendulum_1": {
        "name": "Pendulum 1",
        "kind": "group",
        "panel": "combo",
        "effect_id": "6801020706716455437",
        "resource_id": "6801020706716455437",
        "category_id": "group",
        "category_name": "Combo",
    },
}

# Mapping of friendly color-adjust parameter names to DefaultAdjustBundle subfolders
ADJUST_BUNDLE_MAP: dict[str, tuple[str, str]] = {
    "temperature": ("temperature", "temperature"),
    "brightness": ("brightness", "brightness"),
    "contrast": ("contrast", "contrast"),
    "saturation": ("saturation", "saturation"),
    "vignette": ("vignetting", "vignetting"),
    "fade": ("fade", "fade"),
    "sharpen": ("sharpen", "sharpen"),
    "grain": ("particle", "particle"),
    "highlight": ("highlight", "highlight"),
    "shadow": ("shadow", "shadow"),
}


def scan_projects_for_effects(root_meta_path: Path) -> dict[str, list[dict[str, Any]]]:
    """Learn real named video_effects, transitions, and animations from existing CapCut projects."""
    learned: dict[str, dict[str, dict[str, Any]]] = {
        "video_effect": {},
        "transition": {},
        "animation": {},
    }
    if not root_meta_path.is_file():
        return {k: [] for k in learned}

    try:
        rm = json.loads(root_meta_path.read_text(encoding="utf-8"))
    except Exception:
        return {k: [] for k in learned}

    for entry in rm.get("all_draft_store", []):
        fold = entry.get("draft_fold_path", "")
        if not fold:
            continue
        dc_path = Path(fold) / "draft_content.json"
        if not dc_path.is_file():
            continue
        try:
            dc = json.loads(dc_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        mats = dc.get("materials", {})

        for ve in mats.get("video_effects", []):
            eid = str(ve.get("effect_id") or ve.get("resource_id") or "")
            if not eid:
                continue
            local_path = ve.get("path", "") or resolve_cached_effect_path(eid)
            learned["video_effect"][eid] = {
                "kind": "video_effect",
                "name": ve.get("name", ""),
                "effect_id": eid,
                "resource_id": str(ve.get("resource_id") or eid),
                "category_id": str(ve.get("category_id", "")),
                "category_name": str(ve.get("category_name", "")),
                "adjust_params": ve.get("adjust_params", []),
                "local_path": local_path,
                "is_cached_locally": bool(local_path and Path(local_path).exists()),
                "source": f"project:{entry.get('draft_name', '')}",
            }

        for tr in mats.get("transitions", []):
            eid = str(tr.get("effect_id") or tr.get("resource_id") or "")
            if not eid:
                continue
            local_path = tr.get("path", "") or resolve_cached_effect_path(eid)
            learned["transition"][eid] = {
                "kind": "transition",
                "name": tr.get("name", ""),
                "effect_id": eid,
                "resource_id": str(tr.get("resource_id") or eid),
                "category_id": str(tr.get("category_id", "")),
                "category_name": str(tr.get("category_name", "")),
                "is_overlap": bool(tr.get("is_overlap", True)),
                "local_path": local_path,
                "is_cached_locally": bool(local_path and Path(local_path).exists()),
                "source": f"project:{entry.get('draft_name', '')}",
            }

        for ma in mats.get("material_animations", []):
            for anim in ma.get("animations", []):
                eid = str(anim.get("id") or anim.get("resource_id") or anim.get("effect_id") or "")
                if not eid:
                    continue
                local_path = anim.get("path", "") or resolve_cached_effect_path(eid)
                learned["animation"][eid] = {
                    "kind": "animation",
                    "anim_type": anim.get("type", "in"),
                    "panel": anim.get("panel", "intro"),
                    "name": anim.get("name", ""),
                    "effect_id": eid,
                    "resource_id": str(anim.get("resource_id") or eid),
                    "category_id": str(anim.get("category_id", "")),
                    "category_name": str(anim.get("category_name", "")),
                    "local_path": local_path,
                    "is_cached_locally": bool(local_path and Path(local_path).exists()),
                    "source": f"project:{entry.get('draft_name', '')}",
                }

    return {k: list(v.values()) for k, v in learned.items()}


_CLOUD_CATALOG_CACHE: dict[str, list[dict[str, Any]]] | None = None
_CLOUD_CATALOG_PATH = Path(__file__).resolve().parent / "cloud_catalog.json"


def load_cloud_catalog() -> dict[str, list[dict[str, Any]]]:
    """Load the static CapCut cloud metadata table (filters, transitions, animations, video effects)."""
    global _CLOUD_CATALOG_CACHE
    if _CLOUD_CATALOG_CACHE is not None:
        return _CLOUD_CATALOG_CACHE
    if _CLOUD_CATALOG_PATH.is_file():
        try:
            _CLOUD_CATALOG_CACHE = json.loads(_CLOUD_CATALOG_PATH.read_text(encoding="utf-8"))
            return _CLOUD_CATALOG_CACHE
        except Exception:
            pass
    _CLOUD_CATALOG_CACHE = {"filter": [], "transition": [], "animation": [], "video_effect": []}
    return _CLOUD_CATALOG_CACHE


def list_catalog(
    root_meta_path: Path,
    kind: str = "all",
    query: str = "",
    free_only: bool = False,
    limit: int = 100,
    include_unnamed_cache: bool = False,
) -> dict[str, Any]:
    """Return combined catalog of learned project effects, built-in presets, and CapCut cloud catalog."""
    learned = scan_projects_for_effects(root_meta_path)
    cloud = load_cloud_catalog()
    items: list[dict[str, Any]] = []
    seen_ids: set[tuple[str, str]] = set()

    def add_item(it: dict[str, Any]) -> None:
        key = (it["kind"], str(it["effect_id"]))
        if key in seen_ids:
            return
        seen_ids.add(key)
        items.append(it)

    # 1. Learned from user's real projects first (highest fidelity, guaranteed real IDs)
    for k in ("video_effect", "transition", "animation"):
        for it in learned[k]:
            it.setdefault("is_vip", False)
            add_item(it)

    # 2. Built-in curated transitions
    for key, tr in BUILTIN_TRANSITIONS.items():
        lp = resolve_cached_effect_path(tr["effect_id"])
        add_item(
            {
                "kind": "transition",
                "preset_key": key,
                "name": tr["name"],
                "effect_id": tr["effect_id"],
                "resource_id": tr["resource_id"],
                "category_id": tr["category_id"],
                "category_name": tr["category_name"],
                "is_overlap": tr["is_overlap"],
                "is_vip": False,
                "local_path": lp,
                "is_cached_locally": bool(lp),
                "source": "builtin",
            }
        )

    # 3. Built-in curated animations
    for key, an in BUILTIN_ANIMATIONS.items():
        lp = resolve_cached_effect_path(an["effect_id"])
        add_item(
            {
                "kind": "animation",
                "preset_key": key,
                "anim_type": an["kind"],
                "panel": an["panel"],
                "name": an["name"],
                "effect_id": an["effect_id"],
                "resource_id": an["resource_id"],
                "category_id": an["category_id"],
                "category_name": an["category_name"],
                "is_vip": False,
                "local_path": lp,
                "is_cached_locally": bool(lp),
                "source": "builtin",
            }
        )

    # 4. CapCut Cloud Catalog (filters, transitions, animations, video_effects)
    kind_norm = (kind or "all").strip().lower()
    cloud_kinds = [kind_norm] if kind_norm in cloud else list(cloud.keys())
    for ck in cloud_kinds:
        for entry in cloud.get(ck, []):
            eid = str(entry.get("effect_id") or entry.get("resource_id") or "")
            if not eid or (ck, eid) in seen_ids:
                continue
            lp = resolve_cached_effect_path(eid)
            it: dict[str, Any] = {
                "kind": ck,
                "preset_key": entry.get("key", ""),
                "name": entry.get("name", entry.get("key", "")),
                "effect_id": eid,
                "resource_id": str(entry.get("resource_id") or eid),
                "category_id": "",
                "category_name": entry.get("category_name", ck),
                "is_vip": bool(entry.get("is_vip", False)),
                "local_path": lp,
                "is_cached_locally": bool(lp),
                "source": "cloud_catalog",
            }
            if ck == "transition":
                it["is_overlap"] = bool(entry.get("is_overlap", True))
                it["default_duration_us"] = int(entry.get("default_duration_us", 500000))
            elif ck == "animation":
                it["anim_type"] = entry.get("anim_type", "in")
                it["panel"] = entry.get("panel", "intro")
                it["default_duration_us"] = int(entry.get("default_duration_us", 500000))
            elif ck == "video_effect":
                it["adjust_params"] = entry.get("adjust_params", [])
            add_item(it)

    # 5. Count total cached bundles on disk
    cdir = find_cache_effect_dir()
    cached_ids: list[str] = []
    if cdir and cdir.is_dir():
        cached_ids = sorted(d.name for d in cdir.iterdir() if d.is_dir())
        if include_unnamed_cache:
            known_eids = {it["effect_id"] for it in items}
            for cid in cached_ids:
                if cid not in known_eids:
                    add_item(
                        {
                            "kind": "cached_raw",
                            "name": f"cached_{cid}",
                            "effect_id": cid,
                            "resource_id": cid,
                            "category_id": "",
                            "category_name": "cache",
                            "is_vip": False,
                            "local_path": resolve_cached_effect_path(cid),
                            "is_cached_locally": True,
                            "source": "cache",
                        }
                    )

    if kind_norm != "all":
        items = [it for it in items if it["kind"] == kind_norm]

    if free_only:
        items = [it for it in items if not it.get("is_vip", False)]

    q = (query or "").strip().lower()
    if q:
        items = [
            it
            for it in items
            if q in it.get("name", "").lower()
            or q in it.get("preset_key", "").lower()
            or q in str(it.get("effect_id", "")).lower()
            or q in it.get("category_name", "").lower()
        ]

    total_matched = len(items)
    if limit and limit > 0:
        items = items[:limit]

    dab = find_default_adjust_bundle_dir()
    return {
        "cache_dir": _fwd(cdir) if cdir else "",
        "total_cached_effect_bundles": len(cached_ids),
        "cloud_catalog_counts": {k: len(v) for k, v in cloud.items()},
        "default_adjust_bundle_dir": _fwd(dab) if dab else "",
        "supported_adjust_params": sorted(ADJUST_BUNDLE_MAP.keys()),
        "total_matched": total_matched,
        "count": len(items),
        "items": items,
    }


def resolve_effect_spec(
    root_meta_path: Path,
    kind: str,
    name_or_id: str,
) -> dict[str, Any]:
    """Resolve a preset key, localized name, or raw numeric effect_id into a full spec."""
    needle = (name_or_id or "").strip()
    if not needle:
        raise ValueError(f"Empty {kind} name or ID")
    low = needle.lower()

    cat = list_catalog(root_meta_path, kind=kind, limit=0, include_unnamed_cache=False)
    for it in cat["items"]:
        if (
            low == it.get("preset_key", "").lower()
            or low == it.get("name", "").lower()
            or needle == str(it.get("effect_id", ""))
            or needle == str(it.get("resource_id", ""))
        ):
            return it

    # Partial name/key match
    for it in cat["items"]:
        if low in it.get("name", "").lower() or low in it.get("preset_key", "").lower():
            return it

    # Fallback: treat raw numeric ID directly
    if needle.isdigit():
        lp = resolve_cached_effect_path(needle)
        return {
            "kind": kind,
            "name": needle,
            "effect_id": needle,
            "resource_id": needle,
            "category_id": "",
            "category_name": "",
            "is_overlap": True,
            "is_vip": False,
            "anim_type": "in",
            "panel": "intro",
            "adjust_params": [],
            "local_path": lp,
            "is_cached_locally": bool(lp),
            "source": "raw_id",
        }

    raise KeyError(f"Unknown {kind}: '{name_or_id}'. Call list_cached_effects(kind='{kind}') to see available entries.")
