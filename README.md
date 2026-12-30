# CapCut Desktop MCP (`capcut-desktop-mcp`)

A lightweight, native **Model Context Protocol (MCP)** server for **CapCut Desktop 10.1+** (`new_version: "199.0.0"`).  
It reads, edits, and builds local CapCut desktop projects directly over `stdio` — with **no background HTTP server** and **no separate FFmpeg installation required** (automatically uses CapCut's bundled `ffmpeg.exe`).

---

## Features

- **Native CapCut 10.1+ Multi-Timeline Sync:** Automatically discovers your CapCut drafts directory from `root_meta_info.json` (including custom draft locations) and atomically synchronizes all draft mirrors (`draft_content.json`, `template-2.tmp`, `draft_content.json.bak` in both root and `Timelines/<main_timeline_id>/`), `draft_meta_info.json`, and `root_meta_info.json`.
- **Safe In-Place Editing:** Inspect and modify existing projects without wiping manual edits on untouched tracks, with automatic rolling backups in `<project>/.mcp_backups/` and lock/running-process warnings.
- **24 MCP Tools:** Project management, media probing (EXIF-aware photos, rotation-aware videos), BPM/beat & energy-curve audio analysis, keyframes, Ken Burns, fades, multi-layer overlays, atomic `batch_build_timeline`, and native CapCut effects.
- **1,198+ Cloud Presets Catalog (`cloud_catalog.json`):**
  - **468** cloud filters (`add_filter`, tagged with `is_vip` so you can filter free-only presets)
  - **116** transitions (`add_transition`)
  - **174** clip animations (`add_animation`: intro / outro / combo)
  - **440** video effects (`add_video_effect`: scene & character)
  - Plus automatic learning of named effects from your local CapCut projects and `Cache/effect` directory, and native `DefaultAdjustBundle` color adjustments (`add_color_adjust`).

---

## Requirements

- **Windows** with **CapCut Desktop 10.x** (International build with unencrypted JSON drafts)
- **Python 3.11+**
- Python packages: `mcp`, `Pillow`, `numpy`

---

## Installation

```bash
git clone https://github.com/Bon-Jorik/capcut-desktop-mcp.git
cd capcut-desktop-mcp
pip install -r requirements.txt
```

---

## MCP Client Configuration

Add `capcut` to your MCP client configuration (e.g., Antigravity `~/.gemini/config/mcp_config.json`, Claude Desktop, or Cursor):

```json
{
  "mcpServers": {
    "capcut": {
      "command": "python",
      "args": [
        "/absolute/path/to/capcut-desktop-mcp/server.py"
      ]
    }
  }
}
```

> **Tip (Windows):** If `python` is not on your system `PATH`, point `"command"` directly to your `python.exe` (e.g. `C:\\Users\\<you>\\AppData\\Local\\Programs\\Python\\Python311\\python.exe`).

---

## Available Tools (24)

### Project Management
| Tool | Description |
|---|---|
| `list_projects` | List all CapCut projects registered in `root_meta_info.json` |
| `inspect_project` | Inspect canvas, FPS, tracks, segments, keyframes, and lock status |
| `create_project` | Create a new CapCut 10.1 multi-timeline draft and register it |
| `duplicate_project` | Safely clone an existing project under a new name |
| `configure_canvas` | Update resolution, aspect ratio label, and FPS |
| `clear_project_timeline` | Clear all tracks and materials (with automatic backup) |

### Media & Audio Analysis
| Tool | Description |
|---|---|
| `probe_media` | Probe photo (EXIF orientation), video (rotation/fps/duration), or audio |
| `probe_directory` | Scan a folder of media assets with orientation & duration metadata |
| `analyze_audio_beats` | Estimate BPM, beat timestamps, 2s RMS energy curve, and section boundaries |

### Timeline Editing & Motion
| Tool | Description |
|---|---|
| `add_media_clip` | Add a photo or video clip (`fit`/`cover`, blur background, speed, transform) |
| `add_audio_clip` | Add an audio clip with fade-in/fade-out and volume control |
| `add_text_overlay` | Add styled text overlays (supports Cyrillic via CapCut's bundled fonts) |
| `add_keyframes` | Set sorted keyframes (`scale`, `pos_x`, `pos_y`, `rotation`, `alpha`, `volume`) |
| `add_ken_burns` | Apply smooth zoom/pan across a segment's duration |
| `add_fade` | Apply offline-safe alpha fade-in / fade-out keyframes |
| `update_segment` | Modify timing, volume, or transform of an existing segment |
| `delete_segment` | Delete a segment and garbage-collect unreferenced materials |
| `batch_build_timeline` | Atomically assemble an entire multi-track timeline in one tool call |

### Native CapCut Effects, Filters & Transitions
| Tool | Description |
|---|---|
| `list_cached_effects` | Search the 1,198-entry cloud catalog, learned project effects, and local cache |
| `add_filter` | Apply a CapCut cloud filter globally on a filter track or to a single clip |
| `add_transition` | Attach a CapCut transition preset (e.g. `mix`, `dissolve`, `light_leak`, etc.) |
| `add_animation` | Attach a native intro / outro / combo animation to a segment |
| `add_video_effect` | Add a native video effect on an effect track with adjustable parameters |
| `add_color_adjust` | Add a native color adjustment layer (`DefaultAdjustBundle`) |

---

## Important Usage Note

**Close the target project in CapCut (return to CapCut's Home screen or quit CapCut) before editing it via MCP.** CapCut caches open projects in memory and will overwrite external disk changes when closing an open timeline.

---

## Running Tests

```bash
python tests/test_capcut_mcp.py
```

The test suite runs in an isolated temporary directory using synthetic media assets and verifies engine operations, CapCut 10.1 multi-timeline mirror consistency, reference integrity, and live MCP `stdio` JSON-RPC protocol compliance.

---

## Architecture

- `server.py` — FastMCP `stdio` entrypoint exposing all 24 tools
- `capcut_engine.py` — CapCut 10.1 multi-timeline draft reader/writer and atomic sync engine
- `media_probe.py` — Pillow + `ffmpeg` media prober and `numpy` spectral-flux beat analyzer
- `effects_catalog.py` — Unified lookup across learned project effects, local `Cache/effect`, and cloud metadata
- `cloud_catalog.json` — Static catalog of CapCut International cloud filters, transitions, animations, and video effects

---

## Acknowledgements

Cloud effect/filter/transition/animation metadata in `cloud_catalog.json` was extracted from the open-source [VectCutAPI](https://github.com/sun-guannan/VectCutAPI) / [pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft) projects.

## License

[MIT](LICENSE)
