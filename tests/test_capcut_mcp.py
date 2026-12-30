"""Self-contained automated test suite for capcut-desktop-mcp (engine + live stdio MCP).

Uses only synthetic temporary media assets (no personal files or real CapCut drafts touched).
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from capcut_engine import CapCutEngine  # noqa: E402
from media_probe import analyze_audio_beats, find_ffmpeg, probe_directory, probe_media  # noqa: E402

PYTHON_EXE = sys.executable
SERVER_PY = str(BASE_DIR / "server.py")


def _make_synthetic_assets(media_dir: Path) -> dict[str, Path]:
    media_dir.mkdir(parents=True, exist_ok=True)

    # 1. Landscape & portrait JPEG photos
    land_jpg = media_dir / "sample_landscape.jpg"
    Image.new("RGB", (1920, 1080), (40, 120, 200)).save(land_jpg, quality=85)

    port_jpg = media_dir / "sample_portrait.jpg"
    Image.new("RGB", (1080, 1920), (200, 140, 60)).save(port_jpg, quality=85)

    # 2. Synthetic 120 BPM rhythmic WAV audio (8 seconds)
    wav_path = media_dir / "sample_120bpm.wav"
    sr = 22050
    dur = 8.0
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / sr
    sig = 0.08 * np.sin(2.0 * math.pi * 220.0 * t)
    # Add percussive clicks every 0.5s (120 BPM)
    for beat_t in np.arange(0.0, dur, 0.5):
        i0 = int(beat_t * sr)
        burst_len = min(int(0.04 * sr), n - i0)
        if burst_len > 0:
            bt = np.arange(burst_len, dtype=np.float32) / sr
            sig[i0 : i0 + burst_len] += 0.7 * np.exp(-bt * 80.0) * np.sin(2.0 * math.pi * 120.0 * bt)
    pcm16 = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())

    return {"land_jpg": land_jpg, "port_jpg": port_jpg, "wav": wav_path}


def assert_mirror_and_refs(draft_dir: Path) -> None:
    dc_root = (draft_dir / "draft_content.json").read_text(encoding="utf-8")
    t2_root = (draft_dir / "template-2.tmp").read_text(encoding="utf-8")
    assert dc_root == t2_root, "Root draft_content.json != template-2.tmp"

    tl_proj = json.loads((draft_dir / "Timelines" / "project.json").read_text(encoding="utf-8"))
    main_tid = tl_proj["main_timeline_id"]
    tl_dir = draft_dir / "Timelines" / main_tid
    assert tl_dir.is_dir(), f"Missing timeline dir: {tl_dir}"
    dc_tl = (tl_dir / "draft_content.json").read_text(encoding="utf-8")
    t2_tl = (tl_dir / "template-2.tmp").read_text(encoding="utf-8")
    assert dc_root == dc_tl, "Root draft_content.json != timeline draft_content.json"
    assert dc_root == t2_tl, "Root draft_content.json != timeline template-2.tmp"

    dc = json.loads(dc_root)
    all_mat_ids = set()
    for _, v in dc["materials"].items():
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict) and "id" in item:
                    all_mat_ids.add(item["id"])

    for tr in dc["tracks"]:
        for seg in tr["segments"]:
            assert seg["material_id"] in all_mat_ids, f"Dangling material_id: {seg['material_id']}"
            for ref in seg.get("extra_material_refs", []):
                assert ref in all_mat_ids, f"Dangling extra_material_ref: {ref}"


def test_engine_isolated() -> None:
    ffmpeg = find_ffmpeg()
    print(f"[INFO] ffmpeg detected: {ffmpeg or 'NONE (audio/video probe tests will be skipped)'}")

    with tempfile.TemporaryDirectory(prefix="capcut_mcp_test_") as td:
        tmp = Path(td)
        assets = _make_synthetic_assets(tmp / "media")

        # Image probing (always available via Pillow)
        img_meta = probe_media(str(assets["land_jpg"]))
        assert img_meta["media_type"] == "photo" and img_meta["orientation"] == "landscape"
        port_meta = probe_media(str(assets["port_jpg"]))
        assert port_meta["media_type"] == "photo" and port_meta["orientation"] == "portrait"

        if ffmpeg:
            wav_meta = probe_media(str(assets["wav"]))
            assert wav_meta["media_type"] == "audio" and abs(wav_meta["duration_sec"] - 8.0) < 0.2
            dir_info = probe_directory(str(tmp / "media"))
            assert dir_info["counts"] == {"photo": 2, "video": 0, "audio": 1}, dir_info["counts"]
            beats = analyze_audio_beats(str(assets["wav"]))
            assert 60 <= beats["bpm"] <= 180 and len(beats["beats_sec"]) >= 8
            print(f"[OK] probe & beat analysis passed (BPM={beats['bpm']}, beats={beats['beat_count']})")

        drafts_root = tmp / "drafts"
        drafts_root.mkdir()
        root_meta = tmp / "root_meta_info.json"
        root_meta.write_text(
            json.dumps({"all_draft_store": [], "draft_ids": 0, "root_path": str(drafts_root).replace("\\", "/")}),
            encoding="utf-8",
        )

        eng = CapCutEngine(root_meta_path=root_meta, drafts_root=drafts_root)
        created = eng.create_project("test_proj", width=1920, height=1080, fps=30.0)
        assert created["project"] == "test_proj"
        assert len(eng.list_projects()["projects"]) == 1

        dup = eng.duplicate_project("test_proj", "test_proj_copy")
        assert dup["project"] == "test_proj_copy"
        assert len(eng.list_projects()["projects"]) == 2

        eng.configure_canvas("test_proj", 1920, 1080, fps=60.0)

        audio_clips = (
            [{"file_path": str(assets["wav"]), "start_sec": 0.0, "duration_sec": 6.0, "fade_in_sec": 0.5, "fade_out_sec": 0.5}]
            if ffmpeg
            else []
        )

        spec = {
            "clear_existing": True,
            "canvas": {"width": 1920, "height": 1080, "fps": 60.0},
            "clips": [
                {
                    "file_path": str(assets["land_jpg"]),
                    "duration_sec": 3.0,
                    "fill_mode": "cover",
                    "ken_burns": {"start_scale": 1.0, "end_scale": 1.12},
                    "fade_in_sec": 0.3,
                    "transition": {"name": "mix", "duration_sec": 0.4},
                },
                {
                    "file_path": str(assets["port_jpg"]),
                    "duration_sec": 3.0,
                    "blur_background": True,
                    "ken_burns": {"start_scale": 1.0, "end_scale": 1.08},
                },
            ],
            "audio_clips": audio_clips,
            "texts": [
                {
                    "text": "CapCut MCP Test",
                    "start_sec": 0.3,
                    "duration_sec": 2.5,
                    "font_size": 9.0,
                    "pos_y": -0.7,
                    "fade_in_sec": 0.3,
                    "fade_out_sec": 0.3,
                }
            ],
        }
        res = eng.batch_build_timeline("test_proj", spec)
        assert res["media_added"] == 2 and res["texts_added"] == 1
        assert abs(res["project_state"]["duration_sec"] - 6.0) < 0.05

        proj_dir = drafts_root / "test_proj"
        assert_mirror_and_refs(proj_dir)

        # Native animations, transitions, video effects, color adjust & cloud filters
        second_seg_id = res["clips"][1]["segment_id"]
        anim_res = eng.add_animation("test_proj", second_seg_id, "fade_in", duration_sec=0.5)
        assert anim_res["animation_name"] == "Fade In" and anim_res["kind"] == "in"

        tr_res = eng.add_transition("test_proj", second_seg_id, duration_sec=0.4, transition_name="light_leak")
        assert tr_res["transition_name"] == "light_leak"

        ve_res = eng.add_video_effect("test_proj", "7705793310354394388", start_sec=1.0, duration_sec=2.0, adjust_params={"effects_adjust_speed": 0.4})
        assert ve_res["effect_id"] == "7705793310354394388"

        adj_res = eng.add_color_adjust("test_proj", start_sec=0.0, duration_sec=6.0, temperature=0.12, vignette=0.15, grain=0.08)
        assert adj_res["applied_params"]["temperature"] == 0.12

        flist = eng.list_cached_effects(kind="filter", free_only=True, limit=10)
        assert flist["total_matched"] >= 100 and len(flist["items"]) == 10
        first_free = flist["items"][0]["name"]
        f_global = eng.add_filter("test_proj", first_free, intensity=0.25, start_sec=0.0, duration_sec=6.0)
        assert f_global["intensity"] == 0.25 and not f_global["is_vip"]
        f_seg = eng.add_filter("test_proj", first_free, intensity=0.3, segment_id=second_seg_id)
        assert f_seg["segment_id"] == second_seg_id
        assert_mirror_and_refs(proj_dir)

        # update & delete segment
        first_seg_id = res["clips"][0]["segment_id"]
        eng.update_segment("test_proj", first_seg_id, duration_sec=3.5)
        eng.delete_segment("test_proj", first_seg_id)
        assert_mirror_and_refs(proj_dir)
        print("[OK] Isolated engine + CapCut 10.1 mirror + cloud catalog + ref integrity tests passed")


def _send_rpc(proc: subprocess.Popen[str], obj: dict) -> None:
    assert proc.stdin is not None
    proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
    proc.stdin.flush()


def _read_rpc(proc: subprocess.Popen[str]) -> dict:
    assert proc.stdout is not None
    line = proc.stdout.readline()
    assert line, "Unexpected EOF from MCP server stdout"
    return json.loads(line)


def test_mcp_stdio() -> None:
    proc = subprocess.Popen(
        [PYTHON_EXE, SERVER_PY],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        _send_rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "verify", "version": "1.0"},
                },
            },
        )
        init_resp = _read_rpc(proc)
        assert init_resp.get("id") == 1 and "result" in init_resp, init_resp

        _send_rpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        _send_rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools_resp = _read_rpc(proc)
        tools = tools_resp["result"]["tools"]
        tool_names = sorted(t["name"] for t in tools)
        assert len(tool_names) == 24, f"Expected 24 tools, got {len(tool_names)}: {tool_names}"
        print(f"[OK] MCP tools/list returned {len(tool_names)} tools")

        _send_rpc(
            proc,
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_cached_effects", "arguments": {"kind": "filter", "free_only": True, "limit": 5}}},
        )
        eff_resp = _read_rpc(proc)
        assert "result" in eff_resp and not eff_resp["result"].get("isError"), eff_resp
        eff_data = json.loads(eff_resp["result"]["content"][0]["text"])
        assert eff_data["total_matched"] >= 100 and eff_data["cloud_catalog_counts"]["filter"] >= 400
        print(f"[OK] MCP list_cached_effects cloud catalog: {eff_data['cloud_catalog_counts']}")
    finally:
        if proc.stdin:
            proc.stdin.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    test_engine_isolated()
    test_mcp_stdio()
    print("\nALL TESTS PASSED")
