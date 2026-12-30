"""Media probing and lightweight audio beat analysis for CapCut MCP.

Uses only Python stdlib, Pillow (PIL), numpy, and an auto-discovered ffmpeg.exe
(preferring the copy bundled with CapCut Desktop).
"""

from __future__ import annotations

import glob
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}

_FFMPEG_CACHE: str | None = None

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_VIDEO_RES_RE = re.compile(r"Stream\s+#\d+:\d+.*?Video:.*?(\d{2,5})x(\d{2,5})")
_VIDEO_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s+fps")
_DISPLAYMATRIX_ROT_RE = re.compile(
    r"displaymatrix:\s*rotation\s+of\s+(-?\d+(?:\.\d+)?)\s+degrees", re.IGNORECASE
)
_TAG_ROT_RE = re.compile(r"\brotate\s*:\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)
_AUDIO_STREAM_RE = re.compile(r"Stream\s+#\d+:\d+.*?Audio:([^\r\n]+)")
_AUDIO_SR_RE = re.compile(r"(\d+)\s+Hz")


def _parse_version_tuple(path: str) -> tuple[int, ...]:
    parent_name = Path(path).parent.name
    nums = re.findall(r"\d+", parent_name)
    return tuple(int(n) for n in nums) if nums else (0,)


def find_ffmpeg() -> str | None:
    """Find CapCut's bundled ffmpeg.exe (highest version) or system ffmpeg."""
    global _FFMPEG_CACHE
    if _FFMPEG_CACHE and os.path.isfile(_FFMPEG_CACHE):
        return _FFMPEG_CACHE

    local_appdata = os.environ.get("LOCALAPPDATA", "")
    candidates: list[str] = []
    if local_appdata:
        pattern = os.path.join(local_appdata, "CapCut", "Apps", "*", "ffmpeg.exe")
        candidates.extend(p for p in glob.glob(pattern) if os.path.isfile(p))

    if candidates:
        candidates.sort(key=_parse_version_tuple, reverse=True)
        _FFMPEG_CACHE = candidates[0]
        return _FFMPEG_CACHE

    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        _FFMPEG_CACHE = sys_ffmpeg
        return _FFMPEG_CACHE

    return None


def _orientation_label(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "unknown"
    if width > height:
        return "landscape"
    if height > width:
        return "portrait"
    return "square"


def probe_image(path: str) -> dict[str, Any]:
    """Probe an image file using Pillow, accounting for EXIF orientation."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Image file not found: {p}")

    size_bytes = p.stat().st_size
    with Image.open(p) as img:
        width, height = img.size
        exif_orientation = 1
        try:
            exif = img.getexif()
            if exif:
                exif_orientation = int(exif.get(274, 1) or 1)
        except Exception:
            exif_orientation = 1

    if exif_orientation in (5, 6, 7, 8):
        width, height = height, width

    return {
        "path": str(p).replace("\\", "/"),
        "name": p.name,
        "media_type": "photo",
        "width": int(width),
        "height": int(height),
        "orientation": _orientation_label(width, height),
        "exif_orientation": exif_orientation,
        "fps": None,
        "rotation": 0,
        "duration_us": 10_800_000_000,  # CapCut default photo duration (3h)
        "duration_sec": None,
        "has_audio": False,
        "sample_rate": None,
        "channels": None,
        "size_bytes": size_bytes,
    }


def _parse_channels(audio_line: str) -> int | None:
    low = audio_line.lower()
    if "mono" in low:
        return 1
    if "stereo" in low:
        return 2
    m = re.search(r"\b(\d+)\.(\d+)\b", low)
    if m:
        return int(m.group(1)) + int(m.group(2))
    m2 = re.search(r"\b(\d+)\s+channels?\b", low)
    if m2:
        return int(m2.group(1))
    return None


def probe_video_or_audio(path: str) -> dict[str, Any]:
    """Probe a video or audio file via `ffmpeg -hide_banner -i`."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Media file not found: {p}")

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg executable not found (checked CapCut Apps and PATH).")

    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(p)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    info = (proc.stderr or "") + "\n" + (proc.stdout or "")

    ext = p.suffix.lower()
    is_audio_ext = ext in AUDIO_EXTS

    duration_sec: float | None = None
    duration_us: int | None = None
    dm = _DURATION_RE.search(info)
    if dm:
        hh, mm, ss = int(dm.group(1)), int(dm.group(2)), float(dm.group(3))
        duration_sec = round(hh * 3600 + mm * 60 + ss, 6)
        duration_us = int(round(duration_sec * 1_000_000))

    width = 0
    height = 0
    fps: float | None = None
    rotation = 0.0
    has_video_stream = False

    # Ignore attached cover art streams (mjpeg/png attached pic) for audio files.
    if not is_audio_ext:
        vm = _VIDEO_RES_RE.search(info)
        if vm:
            has_video_stream = True
            width = int(vm.group(1))
            height = int(vm.group(2))
            line_start = info.rfind("\n", 0, vm.start()) + 1
            line_end = info.find("\n", vm.end())
            video_line = info[line_start : (len(info) if line_end == -1 else line_end)]
            fm = _VIDEO_FPS_RE.search(video_line)
            if fm:
                fps = float(fm.group(1))

        rm = _DISPLAYMATRIX_ROT_RE.search(info) or _TAG_ROT_RE.search(info)
        if rm:
            rotation = float(rm.group(1))
            norm_rot = int(round(abs(rotation))) % 360
            if norm_rot in (90, 270) and width > 0 and height > 0:
                width, height = height, width

    am = _AUDIO_STREAM_RE.search(info)
    has_audio = am is not None
    sample_rate: int | None = None
    channels: int | None = None
    if am:
        aline = am.group(1)
        srm = _AUDIO_SR_RE.search(aline)
        if srm:
            sample_rate = int(srm.group(1))
        channels = _parse_channels(aline)

    media_type = "video" if (has_video_stream and not is_audio_ext) else "audio"

    return {
        "path": str(p).replace("\\", "/"),
        "name": p.name,
        "media_type": media_type,
        "width": int(width),
        "height": int(height),
        "orientation": _orientation_label(width, height) if media_type == "video" else "none",
        "fps": fps,
        "rotation": rotation,
        "duration_us": duration_us if duration_us is not None else 0,
        "duration_sec": duration_sec if duration_sec is not None else 0.0,
        "has_audio": has_audio,
        "sample_rate": sample_rate,
        "channels": channels,
        "size_bytes": p.stat().st_size,
    }


def probe_media(path: str) -> dict[str, Any]:
    """Dispatch media probing by file extension."""
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTS:
        return probe_image(path)
    if ext in VIDEO_EXTS or ext in AUDIO_EXTS:
        return probe_video_or_audio(path)
    raise ValueError(f"Unsupported media extension '{ext}' for file: {path}")


def probe_directory(dir_path: str, recursive: bool = False) -> dict[str, Any]:
    """Scan a directory and probe all supported media files."""
    root = Path(dir_path).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Directory not found: {root}")

    supported = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS
    iterator = root.rglob("*") if recursive else root.iterdir()
    paths = sorted(
        (p for p in iterator if p.is_file() and p.suffix.lower() in supported),
        key=lambda p: p.name.lower(),
    )

    items: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    counts = {"photo": 0, "video": 0, "audio": 0}
    total_size = 0

    for p in paths:
        try:
            meta = probe_media(str(p))
            items.append(meta)
            counts[meta["media_type"]] = counts.get(meta["media_type"], 0) + 1
            total_size += int(meta.get("size_bytes", 0))
        except Exception as exc:
            errors.append({"path": str(p).replace("\\", "/"), "error": str(exc)})

    return {
        "directory": str(root).replace("\\", "/"),
        "recursive": recursive,
        "total_files": len(items),
        "counts": counts,
        "total_size_mb": round(total_size / (1024 * 1024), 2),
        "items": items,
        "errors": errors,
    }


def analyze_audio_beats(audio_path: str, hop_sec: float = 0.02) -> dict[str, Any]:
    """Decode audio with ffmpeg and estimate BPM, beat times, and energy profile."""
    p = Path(audio_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Audio file not found: {p}")

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg executable not found (checked CapCut Apps and PATH).")

    sr = 22050
    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(p),
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            str(sr),
            "pipe:1",
        ],
        capture_output=True,
        timeout=120,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg audio decode failed for {p}: {err}")

    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    duration_sec = float(len(samples)) / sr
    if len(samples) < 2048:
        return {
            "path": str(p).replace("\\", "/"),
            "duration_sec": round(duration_sec, 3),
            "bpm": 120.0,
            "beat_interval_sec": 0.5,
            "beats_sec": [],
            "energy_profile_2s": [],
            "section_boundaries_sec": [],
        }

    frame_len = 1024
    hop = max(64, int(round(hop_sec * sr)))
    actual_hop_sec = hop / sr

    n_frames = 1 + (len(samples) - frame_len) // hop
    idx = np.arange(frame_len)[None, :] + (np.arange(n_frames) * hop)[:, None]
    frames = samples[idx]

    # RMS energy per frame.
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)

    # Spectral flux onset envelope using Hann-windowed FFT.
    window = np.hanning(frame_len).astype(np.float32)
    spec = np.abs(np.fft.rfft(frames * window, axis=1))
    log_spec = np.log1p(spec)
    diff = np.diff(log_spec, axis=0, prepend=log_spec[:1])
    onset = np.maximum(0.0, diff).mean(axis=1)

    # Smooth lightly & normalize onset envelope.
    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float32)
    onset_smooth = np.convolve(onset, kernel, mode="same")
    onset_centered = onset_smooth - np.mean(onset_smooth)
    std = float(np.std(onset_centered))
    if std > 1e-9:
        onset_norm = onset_centered / std
    else:
        onset_norm = onset_centered

    # Autocorrelation for tempo estimation in [65, 165] BPM.
    min_lag = max(1, int(round((60.0 / 165.0) / actual_hop_sec)))
    max_lag = min(len(onset_norm) // 2, int(round((60.0 / 65.0) / actual_hop_sec)))

    ac_full = np.correlate(onset_norm, onset_norm, mode="full")[len(onset_norm) - 1 :]
    if max_lag > min_lag:
        ac_window = ac_full[min_lag : max_lag + 1].copy()
        lags = np.arange(min_lag, max_lag + 1)
        bpms = 60.0 / (lags * actual_hop_sec)
        # Gentle prior favoring common musical tempi (~110 BPM) to avoid octave flips.
        prior = np.exp(-0.5 * ((bpms - 110.0) / 45.0) ** 2)
        weighted = ac_window * (0.7 + 0.3 * prior)
        best_idx = int(np.argmax(weighted))
        best_lag = int(lags[best_idx])
    else:
        best_lag = max(1, int(round(0.5 / actual_hop_sec)))

    beat_interval_sec = best_lag * actual_hop_sec
    bpm = 60.0 / beat_interval_sec

    # Find best phase offset maximizing onset energy at beat positions.
    best_phase = 0
    best_score = -math.inf
    for phase in range(best_lag):
        positions = np.arange(phase, len(onset_smooth), best_lag)
        score = float(np.sum(onset_smooth[positions]))
        if score > best_score:
            best_score = score
            best_phase = phase

    # Generate beat grid with small local peak refinement (+/- 40 ms).
    refine_frames = max(1, int(round(0.04 / actual_hop_sec)))
    beats_sec: list[float] = []
    pos = best_phase
    while pos < len(onset_smooth):
        lo = max(0, pos - refine_frames)
        hi = min(len(onset_smooth), pos + refine_frames + 1)
        peak = lo + int(np.argmax(onset_smooth[lo:hi]))
        t = round(peak * actual_hop_sec, 3)
        if not beats_sec or t > beats_sec[-1] + 0.15:
            beats_sec.append(t)
        pos += best_lag

    # Coarse 2-second RMS energy profile normalized 0..1.
    bin_sec = 2.0
    frames_per_bin = max(1, int(round(bin_sec / actual_hop_sec)))
    rms_max = float(np.max(rms)) if len(rms) else 1.0
    rms_max = rms_max if rms_max > 1e-9 else 1.0

    energy_profile: list[dict[str, float]] = []
    bin_energies: list[float] = []
    for start in range(0, len(rms), frames_per_bin):
        end = min(len(rms), start + frames_per_bin)
        val = float(np.mean(rms[start:end]) / rms_max)
        t_start = round(start * actual_hop_sec, 2)
        t_end = round(min(duration_sec, end * actual_hop_sec), 2)
        energy_profile.append(
            {"start_sec": t_start, "end_sec": t_end, "energy": round(val, 3)}
        )
        bin_energies.append(val)

    # Detect coarse section boundaries where energy shifts noticeably across a 6s window.
    section_boundaries: list[dict[str, Any]] = []
    win = 3  # 3 bins = 6 seconds
    if len(bin_energies) > win * 2:
        diffs: list[tuple[int, float]] = []
        for i in range(win, len(bin_energies) - win):
            before = float(np.mean(bin_energies[i - win : i]))
            after = float(np.mean(bin_energies[i : i + win]))
            diffs.append((i, after - before))
        threshold = max(0.14, float(np.std([abs(d) for _, d in diffs])) * 1.1)
        last_b = -10
        for i, delta in diffs:
            if abs(delta) >= threshold and (i - last_b) >= 4:
                section_boundaries.append(
                    {
                        "time_sec": round(i * bin_sec, 2),
                        "direction": "up" if delta > 0 else "down",
                        "energy_delta": round(delta, 3),
                    }
                )
                last_b = i

    return {
        "path": str(p).replace("\\", "/"),
        "duration_sec": round(duration_sec, 3),
        "bpm": round(bpm, 1),
        "beat_interval_sec": round(beat_interval_sec, 4),
        "beat_count": len(beats_sec),
        "beats_sec": beats_sec,
        "energy_profile_2s": energy_profile,
        "section_boundaries_sec": section_boundaries,
    }
