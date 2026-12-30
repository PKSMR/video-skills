#!/usr/bin/env python3
"""Hardened media inspection utility for product recordings and reference videos.

Capabilities:
  - Stream, format, rotation, CFR/VFR, and audio presence inspection (ffprobe)
  - Real PTS-driven motion & ROI difference scanning via rawvideo gray8 pipe (zero full-res temp PNGs)
  - Audio silence island detection (ffmpeg silencedetect; handles audio-free videos cleanly)
  - Validated frame extraction (bounds-checked, atomic write, decodability verified, stale-file safe)
  - Native coordinate grid overlay and thumbnail contact sheet builder (Pillow)

Dependencies: Python 3.10+, ffprobe/ffmpeg (PATH, --ffmpeg-dir, or local @remotion/compositor-*), optional Pillow.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any


def terminate_process_tree(proc: subprocess.Popen) -> None:
    """Best-effort process-tree termination on Windows and POSIX."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, text=True, timeout=10,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


def run_cmd_with_timeout(cmd: list[str], timeout_s: float | None = 300.0) -> subprocess.CompletedProcess[str]:
    """Run a command with optional execution deadline and process-tree cleanup on timeout."""
    effective_timeout = None if (timeout_s is None or timeout_s == 0) else float(timeout_s)
    popen_kwargs: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True, "encoding": "utf-8", "errors": "replace"}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=effective_timeout)
    except subprocess.TimeoutExpired as exc:
        terminate_process_tree(proc)
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        raise TimeoutError(f"Subprocess timed out after {effective_timeout}s: {cmd[0]}") from exc
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def fail(code: str, message: str, detail: Any = None, exit_code: int = 1) -> int:
    payload: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
    if detail is not None:
        payload["error"]["detail"] = detail
    print(json.dumps(payload, indent=2), file=sys.stderr)
    return exit_code


def find_binary(name: str, ffmpeg_dir: str | None = None) -> str:
    """Locate ffmpeg/ffprobe via explicit dir, PATH, or local Remotion compositor."""
    exe = f"{name}.exe" if os.name == "nt" else name
    if ffmpeg_dir:
        candidate = Path(ffmpeg_dir) / exe
        if candidate.exists():
            return str(candidate)
    which = shutil.which(name) or shutil.which(exe)
    if which:
        return which
    for match in Path.cwd().glob(f"node_modules/@remotion/compositor-*/{exe}"):
        if match.exists():
            return str(match)
    raise FileNotFoundError(f"Could not find {exe}. Install FFmpeg on PATH or pass --ffmpeg-dir.")


def parse_ratio(ratio_str: str | None) -> float | None:
    if not ratio_str or ratio_str in ("0/0", "N/A"):
        return None
    if "/" in ratio_str:
        num, den = ratio_str.split("/", 1)
        try:
            n, d = float(num), float(den)
            return n / d if d != 0 else None
        except ValueError:
            return None
    try:
        return float(ratio_str)
    except ValueError:
        return None


def extract_rotation_deg(v_stream: dict) -> int:
    tags = v_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(float(tags["rotate"])) % 360
        except (ValueError, TypeError):
            pass
    for sd in v_stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                return int(round(float(sd["rotation"]))) % 360
            except (ValueError, TypeError):
                pass
    return 0


def probe_media(ffprobe: str, target: Path, timeout_s: float = 300.0) -> dict:
    cmd = [
        ffprobe, "-v", "error",
        "-show_entries",
        "stream=index,codec_type,codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,sample_rate,channels,bit_rate:stream_tags:stream_side_data",
        "-show_entries", "format=duration,size,bit_rate,format_name:format_tags",
        "-of", "json", str(target),
    ]
    res = run_cmd_with_timeout(cmd, timeout_s=timeout_s)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {res.stderr.strip()}")
    try:
        raw_data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Corrupted ffprobe JSON output: {exc}") from exc

    # Defense-in-depth (F-013): project ffprobe output through strict structural allowlist
    # so arbitrary freeform tags (comment, title, description) are dropped rather than echoed raw.
    skill_root = Path(__file__).resolve().parents[1]
    if str(skill_root) not in sys.path:
        sys.path.insert(0, str(skill_root))
    from video_skills.security import sanitize_untrusted_metadata

    sanitized = sanitize_untrusted_metadata(raw_data)
    data: dict[str, Any] = {
        "streams": sanitized["streams"],
        "format": sanitized["format"],
        "untrusted_metadata": {
            "trust": sanitized["trust"],
            "defense_in_depth_note": sanitized["defense_in_depth_note"],
            "dropped_untrusted_tag_keys": sanitized["dropped_untrusted_tag_keys"],
        },
    }

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream and not a_stream:
        raise RuntimeError("No audio or video streams found in input file.")

    duration = None
    for cand in (fmt.get("duration"), (v_stream or {}).get("duration"), (a_stream or {}).get("duration")):
        if cand is not None:
            try:
                val = float(cand)
                if math.isfinite(val) and val > 0:
                    duration = val
                    break
            except (TypeError, ValueError):
                pass

    summary: dict[str, Any] = {
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "duration_s": round(duration, 6) if duration is not None else None,
    }
    if v_stream:
        w = int(v_stream.get("width") or 0)
        h = int(v_stream.get("height") or 0)
        rot = extract_rotation_deg(v_stream)
        disp_w, disp_h = (h, w) if rot in (90, 270) else (w, h)
        r_fps = parse_ratio(v_stream.get("r_frame_rate"))
        avg_fps = parse_ratio(v_stream.get("avg_frame_rate"))
        is_vfr = (
            r_fps is not None
            and avg_fps is not None
            and abs(r_fps - avg_fps) > max(0.05, 0.01 * max(r_fps, avg_fps))
        )
        summary.update({
            "coded_dimensions": [w, h],
            "rotation_deg": rot,
            "display_dimensions": [disp_w, disp_h],
            "aspect_ratio": round(disp_w / disp_h, 4) if disp_h > 0 else None,
            "r_fps": round(r_fps, 4) if r_fps else None,
            "avg_fps": round(avg_fps, 4) if avg_fps else None,
            "frame_timing": "VFR" if is_vfr else "CFR",
        })

    data["summary"] = summary
    return data


def read_video_pts(ffprobe: str, target: Path, fallback_fps: float | None, duration_s: float | None, timeout_s: float = 300.0) -> list[float]:
    """Read real presentation timestamps from video packets (fast, works for CFR & VFR)."""
    cmd = [
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_packets", "-show_entries", "packet=pts_time,dts_time",
        "-of", "json", str(target),
    ]
    res = run_cmd_with_timeout(cmd, timeout_s=timeout_s)
    pts_list: list[float] = []
    if res.returncode == 0:
        try:
            packets = json.loads(res.stdout).get("packets") or []
            for p in packets:
                raw = p.get("pts_time") if p.get("pts_time") is not None else p.get("dts_time")
                if raw is not None:
                    val = float(raw)
                    if math.isfinite(val):
                        pts_list.append(val)
        except (json.JSONDecodeError, ValueError, TypeError):
            pts_list = []

    if pts_list:
        # Packet PTS can be slightly B-frame reordered in decode order -> sort to presentation order
        pts_sorted = sorted(pts_list)
        if duration_s is not None:
            pts_sorted = [min(duration_s, max(0.0, t)) for t in pts_sorted]
        return pts_sorted

    if fallback_fps and duration_s:
        n = max(1, int(round(duration_s * fallback_fps)))
        return [min(duration_s, i / fallback_fps) for i in range(n)]
    return []


def detect_silences(ffmpeg: str, target: Path, has_audio: bool, noise_db: float, min_dur: float, timeout_s: float = 300.0) -> tuple[list[dict], str | None]:
    if not has_audio:
        return [], "No audio stream present; silence detection skipped."
    cmd = [
        ffmpeg, "-hide_banner", "-i", str(target),
        "-vn", "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
        "-f", "null", "-",
    ]
    res = run_cmd_with_timeout(cmd, timeout_s=timeout_s)
    # Delegate to shared F-010 parser (supports ints, decimals, scientific notation, valid negatives, EOS)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from video_skills.media_utils import parse_silencedetect_stderr
    parsed = parse_silencedetect_stderr(res.stderr)
    return parsed["events"], None


def parse_roi(roi_str: str | None, disp_w: int, disp_h: int, normalized: bool) -> tuple[int, int, int, int] | None:
    if not roi_str:
        return None
    parts = [p.strip() for p in roi_str.split(",")]
    if len(parts) != 4:
        raise ValueError("--roi must have 4 comma-separated numbers: x,y,w,h")
    vals = [float(p) for p in parts]
    if not all(math.isfinite(v) for v in vals):
        raise ValueError("--roi contains non-finite value.")
    if normalized:
        rx, ry, rw, rh = vals
        if not (0.0 <= rx < 1.0 and 0.0 <= ry < 1.0 and rw > 0 and rh > 0 and rx + rw <= 1.001 and ry + rh <= 1.001):
            raise ValueError("Normalized --roi values must satisfy 0 <= x,y < 1 and x+w, y+h <= 1.")
        x, y, w, h = int(round(rx * disp_w)), int(round(ry * disp_h)), max(2, int(round(rw * disp_w))), max(2, int(round(rh * disp_h)))
    else:
        x, y, w, h = int(round(vals[0])), int(round(vals[1])), int(round(vals[2])), int(round(vals[3]))
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > disp_w or y + h > disp_h:
        raise ValueError(f"--roi ({x},{y},{w},{h}) exceeds display bounds ({disp_w}x{disp_h}).")
    return x, y, w, h


def read_png_stream_luma(stream) -> Any:
    """Incrementally yield raw grayscale row-averaged pixel lists from an FFmpeg image2pipe PNG stream."""
    import struct
    import zlib

    buf = bytearray()
    sig = b"\x89PNG\r\n\x1a\n"
    eof = False
    while True:
        # Locate next PNG start
        while True:
            idx = buf.find(sig)
            if idx != -1:
                if idx > 0:
                    del buf[:idx]
                break
            if eof:
                return
            chunk = stream.read(65536)
            if not chunk:
                eof = True
            else:
                buf.extend(chunk)

        # Parse chunks until IEND
        pos = 8
        width = height = 0
        color_type = 2
        idat = bytearray()
        done_frame = False
        while not done_frame:
            while len(buf) < pos + 8:
                chunk = stream.read(65536)
                if not chunk:
                    return
                buf.extend(chunk)
            length = struct.unpack(">I", buf[pos:pos + 4])[0]
            ctype = bytes(buf[pos + 4:pos + 8])
            while len(buf) < pos + 12 + length:
                chunk = stream.read(65536)
                if not chunk:
                    return
                buf.extend(chunk)
            data = bytes(buf[pos + 8:pos + 8 + length])
            pos += 12 + length
            if ctype == b"IHDR":
                width, height, _bit_depth, color_type = struct.unpack(">IIBB", data[:10])
            elif ctype == b"IDAT":
                idat.extend(data)
            elif ctype == b"IEND":
                del buf[:pos]
                done_frame = True

        raw = zlib.decompress(bytes(idat))
        bpp = 1 if color_type == 0 else (3 if color_type == 2 else (4 if color_type == 6 else 3))
        stride = width * bpp
        recon = bytearray(height * stride)
        in_p = 0
        out_p = 0
        for y in range(height):
            flt = raw[in_p]
            in_p += 1
            row = raw[in_p:in_p + stride]
            in_p += stride
            for x in range(stride):
                val = row[x]
                a = recon[out_p + x - bpp] if x >= bpp else 0
                b = recon[out_p - stride + x] if y > 0 else 0
                c = recon[out_p - stride + x - bpp] if (y > 0 and x >= bpp) else 0
                if flt == 1:
                    val = (val + a) & 0xFF
                elif flt == 2:
                    val = (val + b) & 0xFF
                elif flt == 3:
                    val = (val + ((a + b) >> 1)) & 0xFF
                elif flt == 4:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    val = (val + pr) & 0xFF
                recon[out_p + x] = val
            out_p += stride

        if bpp == 1:
            yield bytes(recon)
        else:
            yield bytes((recon[i] * 77 + recon[i + 1] * 150 + recon[i + 2] * 29) >> 8 for i in range(0, len(recon), bpp))


def scan_motion(
    ffmpeg: str,
    ffprobe: str,
    target: Path,
    probe: dict,
    sample_hz: float,
    threshold: float,
    roi_tuple: tuple[int, int, int, int] | None,
    timeout_s: float = 300.0,
) -> dict:
    """Scan luminance motion diffs using image2pipe PNG streaming and true packet PTS timestamps."""
    summary = probe["summary"]
    if not summary.get("has_video"):
        raise ValueError("Cannot run --scan-motion on a media file without a video stream.")
    if not (math.isfinite(sample_hz) and sample_hz > 0):
        raise ValueError(f"--scan-fps must be finite and > 0, got {sample_hz}")
    if not (math.isfinite(threshold) and threshold >= 0):
        raise ValueError(f"--motion-threshold must be finite and >= 0, got {threshold}")

    dur = summary.get("duration_s")
    pts_table = read_video_pts(ffprobe, target, summary.get("avg_fps") or summary.get("r_fps"), dur, timeout_s=timeout_s)

    disp_w, disp_h = summary.get("display_dimensions") or [160, 90]
    aw = 160
    ah = max(2, min(160, int(round(160 * (roi_tuple[3] / roi_tuple[2])) if roi_tuple else round(160 * disp_h / max(1, disp_w)))))
    vf_parts = []
    if roi_tuple:
        rx, ry, rw, rh = roi_tuple
        vf_parts.append(f"crop={rw}:{rh}:{rx}:{ry}")
    vf_parts.append(f"scale={aw}:{ah}")

    cmd = [
        ffmpeg, "-v", "error", "-i", str(target),
        "-vf", ",".join(vf_parts),
        "-an", "-f", "image2pipe", "-c:v", "png", "-",
    ]
    popen_kwargs: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    assert proc.stdout is not None and proc.stderr is not None

    timed_out = [False]
    timer: threading.Timer | None = None
    if timeout_s and timeout_s > 0:
        def _kill() -> None:
            timed_out[0] = True
            terminate_process_tree(proc)
        timer = threading.Timer(timeout_s, _kill)
        timer.daemon = True
        timer.start()

    min_step_s = 1.0 / sample_hz
    last_sample_t = -min_step_s
    prev_buf: bytes | None = None
    events: list[dict] = []
    frame_idx = 0

    try:
        for gray_bytes in read_png_stream_luma(proc.stdout):
            if frame_idx < len(pts_table):
                cur_t = pts_table[frame_idx]
            else:
                fps_fb = summary.get("avg_fps") or summary.get("r_fps") or 30.0
                cur_t = frame_idx / fps_fb
                if dur is not None:
                    cur_t = min(dur, cur_t)

            if dur is None or cur_t <= dur + 1e-6:
                if cur_t - last_sample_t >= min_step_s - 1e-4 or prev_buf is None:
                    if prev_buf is not None and len(gray_bytes) == len(prev_buf):
                        diff = sum(abs(a - b) for a, b in zip(gray_bytes, prev_buf)) / len(gray_bytes)
                        if diff >= threshold:
                            events.append({
                                "time_s": round(min(dur, cur_t) if dur is not None else cur_t, 3),
                                "mean_diff": round(diff, 2),
                            })
                    prev_buf = gray_bytes
                    last_sample_t = cur_t
            frame_idx += 1
    finally:
        if timer is not None:
            timer.cancel()
        proc.stdout.close()
        stderr_txt = proc.stderr.read().decode("utf-8", errors="replace").strip()
        proc.stderr.close()
        rc = proc.wait()

    if timed_out[0]:
        raise TimeoutError(f"Motion scan exceeded timeout ({timeout_s}s)")
    if rc != 0:
        raise RuntimeError(f"Motion scan decode failed: {stderr_txt}")

    return {
        "sample_hz": sample_hz,
        "analysis_grid": [aw, ah],
        "roi_px": list(roi_tuple) if roi_tuple else None,
        "decoded_frames": frame_idx,
        "events": events,
        "scope_note": (
            "Low global mean_diff does not prove the entire UI is static; small cursor blinks, spinner pixels, "
            "or subtle inline text changes require --roi tracking or inspected frame stills."
        ),
    }


def verify_png_valid(path: Path) -> None:
    if not path.exists():
        raise RuntimeError(f"Expected extracted image was not created: {path}")
    if path.stat().st_size == 0:
        raise RuntimeError(f"Extracted image is empty (0 bytes): {path}")
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()
    except ImportError:
        # Fallback header signature verification if Pillow is unavailable
        sig = path.read_bytes()[:8]
        if sig != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError(f"Extracted image lacks valid PNG signature: {path}")
    except Exception as exc:
        raise RuntimeError(f"Extracted image is corrupted or unreadable ({path}): {exc}") from exc


def extract_frames(
    ffmpeg: str,
    target: Path,
    probe: dict,
    timestamps: list[float],
    out_dir: Path,
    draw_grid: bool = False,
    contact_sheet: Path | None = None,
    allow_end_clamp: bool = False,
    overwrite: bool = False,
    timeout_s: float = 300.0,
) -> list[dict]:
    summary = probe["summary"]
    if not summary.get("has_video"):
        raise ValueError("Cannot extract frames from a media file without a video stream.")
    dur = summary.get("duration_s")
    if dur is None or dur <= 0:
        raise ValueError(f"Cannot validate frame extraction timestamps: unknown/non-positive media duration ({dur}).")

    validated_ts: list[float] = []
    for raw_ts in timestamps:
        if not math.isfinite(raw_ts):
            raise ValueError(f"Non-finite timestamp rejected: {raw_ts}")
        if raw_ts < 0.0:
            raise ValueError(f"Negative timestamp rejected ({raw_ts}s). Timestamps must be in [0, {dur:.3f}s].")
        if raw_ts > dur:
            if allow_end_clamp:
                clamped = max(0.0, dur - 0.05)
                validated_ts.append(clamped)
            else:
                raise ValueError(
                    f"Out-of-range timestamp rejected: {raw_ts}s exceeds media duration {dur:.3f}s "
                    f"(pass --allow-end-clamp to snap near EOF)."
                )
        else:
            # Guard exact-EOF timestamp where ffmpeg -ss == duration emits 0 frames
            validated_ts.append(min(raw_ts, max(0.0, dur - 0.02)) if raw_ts >= dur - 0.005 else raw_ts)

    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []
    for req_ts, eff_ts in zip(timestamps, validated_ts):
        out_path = out_dir / f"{target.stem}_{eff_ts:06.2f}s.png"
        if out_path.exists() and not overwrite:
            raise FileExistsError(
                f"Output frame already exists (refusing stale-file reuse or overwrite without --overwrite): {out_path}"
            )
        fd, tmp_name = tempfile.mkstemp(prefix=".frame_", suffix=".png", dir=str(out_dir))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            res = run_cmd_with_timeout(
                [ffmpeg, "-y", "-hide_banner", "-v", "error", "-ss", f"{eff_ts:.4f}", "-i", str(target), "-frames:v", "1", str(tmp_path)],
                timeout_s=timeout_s,
            )
            if res.returncode != 0:
                raise RuntimeError(f"ffmpeg failed at {eff_ts:.3f}s: {res.stderr.strip()}")
            verify_png_valid(tmp_path)

            if draw_grid:
                try:
                    from PIL import Image, ImageDraw
                except ImportError as exc:
                    raise RuntimeError("Optional dependency Pillow is required for --grid (install with: pip install pillow)") from exc
                with Image.open(tmp_path).convert("RGB") as im:
                    w, h = im.size
                    d = ImageDraw.Draw(im)
                    for x in range(0, w, 100):
                        d.line([(x, 0), (x, h)], fill=(255, 80, 0), width=1)
                        d.rectangle([(x + 2, 2), (x + 48, 18)], fill=(20, 20, 20))
                        d.text((x + 4, 4), str(x), fill=(255, 255, 255))
                    for y in range(0, h, 100):
                        d.line([(0, y), (w, y)], fill=(255, 80, 0), width=1)
                        d.rectangle([(2, y + 2), (44, y + 18)], fill=(20, 20, 20))
                        d.text((4, y + 4), str(y), fill=(255, 255, 255))
                    im.save(tmp_path)
                verify_png_valid(tmp_path)

            os.replace(tmp_path, out_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        saved.append({
            "requested_ts_s": req_ts,
            "extracted_ts_s": round(eff_ts, 4),
            "path": str(out_path),
            "size_bytes": out_path.stat().st_size,
        })

    if contact_sheet and saved:
        if contact_sheet.exists() and not overwrite:
            raise FileExistsError(f"Contact sheet already exists without --overwrite: {contact_sheet}")
        try:
            from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError("Optional dependency Pillow is required for --contact-sheet (install with: pip install pillow)") from exc
        cols = min(4, len(saved))
        rows = (len(saved) + cols - 1) // cols
        tw, th = 480, 270
        sheet = Image.new("RGB", (cols * tw, rows * th), (21, 21, 21))
        draw = ImageDraw.Draw(sheet)
        for idx, item in enumerate(saved):
            r, c = divmod(idx, cols)
            with Image.open(item["path"]) as im:
                thumb = im.copy()
                thumb.thumbnail((tw - 12, th - 30))
                sheet.paste(thumb, (c * tw + 6, r * th + 24))
            draw.text((c * tw + 8, r * th + 6), f"{item['extracted_ts_s']:.2f}s", fill=(255, 160, 100))
        contact_sheet.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_cs = tempfile.mkstemp(prefix=".sheet_", suffix=".png", dir=str(contact_sheet.parent))
        os.close(fd)
        tmp_cs_path = Path(tmp_cs)
        try:
            sheet.save(tmp_cs_path)
            verify_png_valid(tmp_cs_path)
            os.replace(tmp_cs_path, contact_sheet)
        except Exception:
            tmp_cs_path.unlink(missing_ok=True)
            raise

    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect video/audio streams, PTS motion/ROI windows, silences, and validated frame stills.")
    parser.add_argument("input", type=Path, help="Input media file")
    parser.add_argument("--ffmpeg-dir", help="Optional directory containing ffmpeg/ffprobe binaries")
    parser.add_argument("--silences", action="store_true", help="Detect audio silence intervals (skips cleanly if no audio)")
    parser.add_argument("--silence-db", type=float, default=-40.0, help="Silence threshold in dB (default -40)")
    parser.add_argument("--silence-dur", type=float, default=0.15, help="Minimum silence duration in s (default 0.15)")
    parser.add_argument("--scan-motion", action="store_true", help="Scan PTS-locked frame diffs to identify scrolls/UI updates")
    parser.add_argument("--scan-fps", type=float, default=2.0, help="Target sampling frequency in Hz (default 2.0)")
    parser.add_argument("--motion-threshold", type=float, default=1.2, help="Mean gray pixel delta threshold (default 1.2)")
    parser.add_argument("--roi", help="Optional ROI box 'x,y,w,h' for localized UI control motion scan")
    parser.add_argument("--roi-normalized", action="store_true", help="Interpret --roi values as normalized [0..1] fractions")
    parser.add_argument("--timestamps", nargs="*", type=float, default=[], help="Validated timestamps (seconds) to extract")
    parser.add_argument("--allow-end-clamp", action="store_true", help="Clamp out-of-range timestamps past duration instead of failing")
    parser.add_argument("--out-dir", type=Path, default=Path("inspect_frames"), help="Output directory for extracted frames")
    parser.add_argument("--grid", action="store_true", help="Overlay 100px native coordinate grid on extracted frames")
    parser.add_argument("--contact-sheet", type=Path, help="Optional PNG path to save thumbnail contact sheet")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting existing extracted frames or contact sheet")
    parser.add_argument("--timeout", type=float, default=300.0, help="Per-subprocess execution deadline in seconds (default 300; 0 requires --allow-no-timeout)")
    parser.add_argument("--allow-no-timeout", action="store_true", help="Explicitly authorize disabling subprocess deadlines when --timeout 0 is set")
    args = parser.parse_args()

    if not math.isfinite(args.timeout) or args.timeout < 0:
        return fail("INVALID_ARGUMENT", f"--timeout must be finite and >= 0, got {args.timeout}")
    if args.timeout == 0 and not args.allow_no_timeout:
        return fail("INVALID_ARGUMENT", "Disabling subprocess timeouts (--timeout 0) requires explicit --allow-no-timeout.")

    if not args.input.exists() or not args.input.is_file():
        return fail("INPUT_NOT_FOUND", f"Input file not found: {args.input}")

    try:
        ffmpeg = find_binary("ffmpeg", args.ffmpeg_dir)
        ffprobe = find_binary("ffprobe", args.ffmpeg_dir)
    except FileNotFoundError as exc:
        return fail("MISSING_FFMPEG", str(exc))

    try:
        probe = probe_media(ffprobe, args.input, timeout_s=args.timeout)
    except TimeoutError as exc:
        return fail("SUBPROCESS_TIMEOUT", str(exc))
    except Exception as exc:
        return fail("CORRUPT_OR_UNREADABLE_MEDIA", str(exc), {"file": str(args.input)})

    warnings: list[str] = []
    report: dict[str, Any] = {"ok": True, "file": str(args.input), "probe": probe, "warnings": warnings}

    try:
        if args.silences:
            silences, sil_warn = detect_silences(
                ffmpeg, args.input, probe["summary"]["has_audio"], args.silence_db, args.silence_dur, timeout_s=args.timeout
            )
            report["silences"] = silences
            if sil_warn:
                warnings.append(sil_warn)

        if args.scan_motion:
            disp = probe["summary"].get("display_dimensions") or [0, 0]
            roi_tuple = parse_roi(args.roi, disp[0], disp[1], args.roi_normalized)
            report["motion_scan"] = scan_motion(
                ffmpeg, ffprobe, args.input, probe, args.scan_fps, args.motion_threshold, roi_tuple, timeout_s=args.timeout
            )

        if args.timestamps:
            report["extracted_frames"] = extract_frames(
                ffmpeg, args.input, probe, args.timestamps, args.out_dir,
                draw_grid=args.grid, contact_sheet=args.contact_sheet,
                allow_end_clamp=args.allow_end_clamp, overwrite=args.overwrite,
                timeout_s=args.timeout,
            )
    except TimeoutError as exc:
        return fail("SUBPROCESS_TIMEOUT", str(exc))
    except FileExistsError as exc:
        return fail("OUTPUT_EXISTS", str(exc), {"hint": "Pass --overwrite or specify a fresh --out-dir."})
    except ValueError as exc:
        return fail("INVALID_ARGUMENT", str(exc))
    except Exception as exc:
        return fail("INSPECTION_FAILED", str(exc))

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
