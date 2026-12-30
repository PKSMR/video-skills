#!/usr/bin/env python3
"""Specification-driven post-render delivery verification utility.

Checks:
  - Video dimensions, frame rate (fractional & integer), frame count, duration tolerance, codec, pix_fmt, color_space
  - Audio presence (configurable via --allow-no-audio), codec, sample rate, channel count, AAC priming overrun check
  - EBU R128 integrated LUFS range, true-peak ceiling, and decoded PCM peak clipping detection
  - Strict full stream decode (-v error) compatible with minimal/stripped Remotion FFmpeg builds
  - Single-pass image2pipe PNG luminance inspection supporting:
      * --check-black-frames (black run detection without FFmpeg blackdetect filter)
      * --check-flashes (every-frame white-flash, near-black, and abrupt luminance-spike detection)
      * --check-pacing (visual-activity MAD, major shift rate, and long static-hold detection)
  - Optional unexpected long audio silence detection and deterministic SHA-256 checksum

NOTE: Successful decode and metadata compliance NEVER certify aesthetic visual quality; visual QA
still requires checking boundary/midpoint stills, encoded-MP4 contact sheets, and real playback.

Dependencies: Python 3.10+, ffprobe/ffmpeg (PATH, --ffmpeg-dir, or local @remotion/compositor-*).
"""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any


def terminate_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, text=True, timeout=10)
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


def run_cmd_with_timeout(cmd: list[str], timeout_s: float | None = 1800.0) -> subprocess.CompletedProcess[str]:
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


def fail(code: str, message: str, exit_code: int = 1) -> int:
    print(json.dumps({"ok": False, "error": {"code": code, "message": message}}, indent=2), file=sys.stderr)
    return exit_code


def find_bin(name: str, ffmpeg_dir: str | None = None) -> str:
    exe = f"{name}.exe" if os.name == "nt" else name
    if ffmpeg_dir and (Path(ffmpeg_dir) / exe).exists():
        return str(Path(ffmpeg_dir) / exe)
    which = shutil.which(name) or shutil.which(exe)
    if which:
        return which
    for m in Path.cwd().glob(f"node_modules/@remotion/compositor-*/{exe}"):
        if m.exists():
            return str(m)
    raise FileNotFoundError(f"Could not find {exe}")


def parse_fps(val: str | None) -> float | None:
    if not val or val in ("0/0", "N/A"):
        return None
    if "/" in val:
        n, d = val.split("/", 1)
        try:
            nf, df = float(n), float(d)
            return nf / df if df != 0 else None
        except ValueError:
            return None
    try:
        return float(val)
    except ValueError:
        return None


def parse_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_png_stream_gray_frames(stream) -> Any:
    """Yield (gray_bytes, mean_luma) per frame from an FFmpeg image2pipe PNG stream (stripped-FFmpeg safe)."""
    import zlib

    buf = bytearray()
    sig = b"\x89PNG\r\n\x1a\n"
    eof = False
    while True:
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
                width, height, _bd, color_type = struct.unpack(">IIBB", data[:10])
            elif ctype == b"IDAT":
                idat.extend(data)
            elif ctype == b"IEND":
                del buf[:pos]
                done_frame = True

        raw = zlib.decompress(bytes(idat))
        bpp = 1 if color_type == 0 else (3 if color_type == 2 else (4 if color_type == 6 else 3))
        stride = width * bpp
        row_step = stride + 1
        # F-009 fast path: 8-bit grayscale (-vf format=gray) + filter=none (-pred none)
        if bpp == 1 and len(raw) >= height * row_step and all(raw[y * row_step] == 0 for y in range(height)):
            out_fast = bytearray(width * height)
            for y in range(height):
                s0 = y * row_step + 1
                out_fast[y * width : (y + 1) * width] = raw[s0 : s0 + width]
            gray = bytes(out_fast)
            mean_y = sum(gray) / max(1, len(gray))
            yield gray, mean_y
            continue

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
            gray = bytes(recon)
        else:
            gray = bytes((recon[i] * 77 + recon[i + 1] * 150 + recon[i + 2] * 29) >> 8 for i in range(0, len(recon), bpp))
        mean_y = sum(gray) / max(1, len(gray))
        yield gray, mean_y


def analyze_video_visual_metrics(
    ffmpeg: str,
    video: Path,
    fps: float,
    check_black: bool,
    max_black_s: float,
    check_flashes: bool,
    white_thresh: float,
    black_thresh: float,
    spike_thresh: float,
    check_pacing: bool,
    pacing_fps: float,
    pacing_shift_thresh: float,
    static_hold_thresh: float,
    static_hold_s: float,
    timeout_s: float = 1800.0,
) -> tuple[list[dict] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Single-pass stripped-FFmpeg-safe visual scan for black runs, every-frame flashes, and pacing/static holds."""
    popen_kwargs: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        [
            ffmpeg, "-v", "error", "-i", str(video),
            "-vf", "scale=64:36,format=gray", "-an",
            "-f", "image2pipe", "-c:v", "png", "-pred", "none", "-compression_level", "0", "-",
        ],
        **popen_kwargs,
    )
    assert proc.stdout is not None and proc.stderr is not None

    # Concurrent bounded stderr drain prevents pipe-buffer deadlock when FFmpeg logs >64 KiB warnings
    stderr_buf = bytearray()
    stderr_max = 256 * 1024

    def _drain_stderr_vis() -> None:
        try:
            while True:
                ch = proc.stderr.read(65536)
                if not ch:
                    break
                if len(stderr_buf) < stderr_max:
                    stderr_buf.extend(ch[: stderr_max - len(stderr_buf)])
        except Exception:
            pass

    t_err = threading.Thread(target=_drain_stderr_vis, daemon=True)
    t_err.start()

    timed_out = [False]
    timer: threading.Timer | None = None
    if timeout_s and timeout_s > 0:
        def _kill() -> None:
            timed_out[0] = True
            terminate_process_tree(proc)
        timer = threading.Timer(timeout_s, _kill)
        timer.daemon = True
        timer.start()

    black_runs: list[dict] = []
    run_start: float | None = None
    luma_thresh = 16.0

    # O(1) memory luminance tracking + bounded sample lists (max 50 items per category)
    max_samples = 50
    min_luma = float("inf")
    max_luma = float("-inf")
    sum_luma = 0.0
    prev_luma: float | None = None
    white_flash_count = 0
    near_black_count = 0
    abrupt_spike_count = 0
    white_frames: list[int] = []
    near_black_frames: list[int] = []
    spikes: list[dict[str, Any]] = []

    sample_stride = max(1, int(round(fps / max(0.1, pacing_fps))))
    eff_pacing_fps = fps / sample_stride
    prev_sampled_gray: bytes | None = None
    pacing_diffs: list[float] = []

    idx = 0
    stderr_txt = ""
    try:
        for gray, mean_y in read_png_stream_gray_frames(proc.stdout):
            t = idx / fps

            if check_black:
                if mean_y <= luma_thresh:
                    if run_start is None:
                        run_start = t
                else:
                    if run_start is not None:
                        dur = t - run_start
                        if dur >= max_black_s:
                            black_runs.append({"start_s": round(run_start, 3), "end_s": round(t, 3), "duration_s": round(dur, 3)})
                        run_start = None

            if check_flashes:
                if mean_y < min_luma:
                    min_luma = mean_y
                if mean_y > max_luma:
                    max_luma = mean_y
                sum_luma += mean_y
                if mean_y >= white_thresh:
                    white_flash_count += 1
                    if len(white_frames) < max_samples:
                        white_frames.append(idx)
                if mean_y <= black_thresh:
                    near_black_count += 1
                    if len(near_black_frames) < max_samples:
                        near_black_frames.append(idx)
                if prev_luma is not None:
                    delta = mean_y - prev_luma
                    if abs(delta) >= spike_thresh:
                        abrupt_spike_count += 1
                        if len(spikes) < max_samples:
                            spikes.append({
                                "frame": idx,
                                "time_s": round(t, 3),
                                "prev_luma": round(prev_luma, 2),
                                "curr_luma": round(mean_y, 2),
                                "delta": round(delta, 2),
                            })
                prev_luma = mean_y

            if check_pacing and (idx % sample_stride == 0):
                if prev_sampled_gray is not None and len(gray) == len(prev_sampled_gray):
                    mad = sum(abs(a - b) for a, b in zip(gray, prev_sampled_gray)) / max(1, len(gray))
                    pacing_diffs.append(mad)
                prev_sampled_gray = gray

            idx += 1

        if check_black and run_start is not None:
            t = idx / fps
            dur = t - run_start
            if dur >= max_black_s:
                black_runs.append({"start_s": round(run_start, 3), "end_s": round(t, 3), "duration_s": round(dur, 3)})
    finally:
        if timer is not None:
            timer.cancel()
        try:
            proc.stdout.close()
        except Exception:
            pass
        if proc.poll() is None and timed_out[0]:
            terminate_process_tree(proc)
        try:
            rc = proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            terminate_process_tree(proc)
            rc = proc.wait(timeout=2.0)
        t_err.join(timeout=1.5)
        if not t_err.is_alive():
            try:
                proc.stderr.close()
            except Exception:
                pass
        stderr_txt = bytes(stderr_buf).decode("utf-8", errors="replace").strip()

    if timed_out[0]:
        raise TimeoutError(f"Visual luminance/pacing scan timed out after {timeout_s}s")
    if rc != 0:
        raise RuntimeError(f"Visual luminance/pacing decode failed (exit {rc}): {stderr_txt}")
    if idx == 0:
        raise RuntimeError("Visual luminance/pacing scan decoded 0 frames from video stream.")

    flash_report: dict[str, Any] | None = None
    if check_flashes:
        flash_report = {
            "frames_checked": idx,
            "white_thresh": white_thresh,
            "black_thresh": black_thresh,
            "spike_thresh": spike_thresh,
            "min_luma": round(min_luma, 2) if idx > 0 else 0.0,
            "max_luma": round(max_luma, 2) if idx > 0 else 0.0,
            "mean_luma": round(sum_luma / max(1, idx), 2),
            "white_flash_count": white_flash_count,
            "near_black_count": near_black_count,
            "abrupt_spike_count": abrupt_spike_count,
            "white_flash_frames": white_frames,
            "near_black_frames": near_black_frames,
            "abrupt_luma_spikes": spikes,
            "samples_truncated": (
                white_flash_count > max_samples or near_black_count > max_samples or abrupt_spike_count > max_samples
            ),
            "passed_no_white_flash": white_flash_count == 0,
            "diagnostic_note": (
                "Heuristic luminance/spike diagnostic only; does not certify WCAG 2.3.1 / photosensitive-epilepsy "
                "compliance. High-key white-canvas films may intentionally exceed --white-thresh."
            ),
        }

    pacing_report: dict[str, Any] | None = None
    if check_pacing:
        dur_s = idx / fps if fps > 0 else 0.0
        major_shift_times: list[float] = []
        for i, diff in enumerate(pacing_diffs):
            if diff > pacing_shift_thresh:
                ts = (i + 1) / eff_pacing_fps
                if not major_shift_times or (ts - major_shift_times[-1]) >= 0.70:
                    major_shift_times.append(round(ts, 2))

        holds: list[dict[str, float]] = []
        hold_start: float | None = None
        for i, diff in enumerate(pacing_diffs):
            if diff < static_hold_thresh:
                if hold_start is None:
                    hold_start = i / eff_pacing_fps
            else:
                if hold_start is not None:
                    hd = (i / eff_pacing_fps) - hold_start
                    if hd >= static_hold_s:
                        holds.append({"start_s": round(hold_start, 2), "end_s": round(i / eff_pacing_fps, 2), "duration_s": round(hd, 2)})
                    hold_start = None
        if hold_start is not None:
            end_t = len(pacing_diffs) / eff_pacing_fps
            hd = end_t - hold_start
            if hd >= static_hold_s:
                holds.append({"start_s": round(hold_start, 2), "end_s": round(end_t, 2), "duration_s": round(hd, 2)})

        static_total = round(sum(h["duration_s"] for h in holds), 2)
        mean_mad = round(sum(pacing_diffs) / max(1, len(pacing_diffs)), 2) if pacing_diffs else 0.0
        shifts_per_min = round(len(major_shift_times) / (dur_s / 60.0), 1) if dur_s > 0 else 0.0
        avg_interval = round(dur_s / max(1, len(major_shift_times)), 2) if dur_s > 0 else 0.0
        pacing_report = {
            "sample_fps": round(eff_pacing_fps, 3),
            "duration_s": round(dur_s, 3),
            "major_shifts": len(major_shift_times),
            "shifts_per_min": shifts_per_min,
            "avg_interval_s": avg_interval,
            "mean_frame_delta": mean_mad,
            "static_holds": holds,
            "static_hold_count": len(holds),
            "static_hold_total_s": static_total,
            "static_hold_ratio": round(static_total / dur_s, 3) if dur_s > 0 else 0.0,
            "diagnostic_note": (
                "Diagnostic visual-activity telemetry only; not a measure of creative quality. "
                "Calm documentaries, minimalist titles, and readable UI walkthroughs intentionally hold longer."
            ),
        }

    return (black_runs if check_black else None), flash_report, pacing_report


def detect_long_silences(ffmpeg: str, video: Path, max_silence_s: float, timeout_s: float = 1800.0) -> list[dict]:
    res = run_cmd_with_timeout(
        [ffmpeg, "-hide_banner", "-i", str(video), "-vn", "-af", f"silencedetect=noise=-50dB:d={max_silence_s}", "-f", "null", "-"],
        timeout_s=timeout_s,
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from video_skills.media_utils import parse_silencedetect_stderr
    parsed = parse_silencedetect_stderr(res.stderr)
    events: list[dict] = []
    for ev in parsed["events"]:
        item: dict[str, Any] = {"silence_start_s": ev["silence_start"]}
        if "silence_end" in ev:
            item["silence_end_s"] = ev["silence_end"]
        if "silence_duration" in ev:
            item["silence_duration_s"] = ev["silence_duration"]
        events.append(item)
    return events


def _read_exact(stream: Any, buf: bytearray, n: int) -> bytes:
    while len(buf) < n:
        chunk = stream.read(max(65536, n - len(buf)))
        if not chunk:
            break
        buf.extend(chunk)
    if len(buf) < n:
        raise RuntimeError(f"Unexpected EOF while parsing WAV RIFF stream (needed {n} bytes, got {len(buf)}).")
    out = bytes(buf[:n])
    del buf[:n]
    return out


def count_clipped_from_wav_stream(stream: Any) -> int:
    """Parse a RIFF/WAVE pcm_s16le stream safely with chunk walking and 1-byte odd-chunk carry."""
    buf = bytearray()
    riff_hdr = _read_exact(stream, buf, 12)
    if riff_hdr[:4] != b"RIFF" or riff_hdr[8:12] != b"WAVE":
        raise RuntimeError(f"Invalid WAV RIFF header: {riff_hdr[:12]!r}")

    data_size: int | None = None
    while True:
        ck_hdr = _read_exact(stream, buf, 8)
        ck_id = ck_hdr[:4]
        ck_size = struct.unpack("<I", ck_hdr[4:8])[0]
        if ck_id == b"data":
            data_size = None if ck_size == 0xFFFFFFFF else ck_size
            break
        skip_bytes = ck_size + (ck_size & 1)  # RIFF chunks are 2-byte word aligned
        remaining_skip = skip_bytes
        while remaining_skip > 0:
            if buf:
                take = min(len(buf), remaining_skip)
                del buf[:take]
                remaining_skip -= take
            else:
                chunk = stream.read(min(65536, remaining_skip))
                if not chunk:
                    raise RuntimeError("Unexpected EOF while skipping WAV metadata chunk.")
                if len(chunk) > remaining_skip:
                    buf.extend(chunk[remaining_skip:])
                    remaining_skip = 0
                else:
                    remaining_skip -= len(chunk)

    clipped = 0
    carry = b""
    bytes_remaining = data_size
    while True:
        if buf:
            chunk = bytes(buf)
            buf.clear()
        else:
            chunk = stream.read(65536)
            if not chunk:
                break
        if bytes_remaining is not None:
            if bytes_remaining <= 0:
                break
            if len(chunk) > bytes_remaining:
                chunk = chunk[:bytes_remaining]
            bytes_remaining -= len(chunk)

        if carry:
            chunk = carry + chunk
            carry = b""
        if len(chunk) & 1:
            carry = chunk[-1:]
            chunk = chunk[:-1]
        if chunk:
            arr = array.array("h")
            arr.frombytes(chunk)
            if sys.byteorder != "little":
                arr.byteswap()
            lo, hi = min(arr), max(arr)
            if hi >= 32767 or lo <= -32767:
                clipped += sum(1 for s in arr if s >= 32767 or s <= -32767)
    return clipped


def count_pcm_clipped_samples(ffmpeg: str, video: Path, timeout_s: float = 1800.0) -> int:
    popen_kwargs: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        [ffmpeg, "-v", "error", "-i", str(video), "-vn", "-c:a", "pcm_s16le", "-f", "wav", "-"],
        **popen_kwargs,
    )
    assert proc.stdout is not None and proc.stderr is not None

    # Concurrent bounded stderr drain prevents pipe-buffer deadlock on noisy audio decodes
    stderr_buf = bytearray()
    stderr_max = 256 * 1024

    def _drain_stderr_pcm() -> None:
        try:
            while True:
                ch = proc.stderr.read(65536)
                if not ch:
                    break
                if len(stderr_buf) < stderr_max:
                    stderr_buf.extend(ch[: stderr_max - len(stderr_buf)])
        except Exception:
            pass

    t_err = threading.Thread(target=_drain_stderr_pcm, daemon=True)
    t_err.start()

    timed_out = [False]
    timer: threading.Timer | None = None
    if timeout_s and timeout_s > 0:
        def _kill() -> None:
            timed_out[0] = True
            terminate_process_tree(proc)
        timer = threading.Timer(timeout_s, _kill)
        timer.daemon = True
        timer.start()

    clipped = 0
    parse_err: Exception | None = None
    try:
        clipped = count_clipped_from_wav_stream(proc.stdout)
    except Exception as exc:
        parse_err = exc
    finally:
        if timer is not None:
            timer.cancel()
        try:
            proc.stdout.close()
        except Exception:
            pass
        if proc.poll() is None and timed_out[0]:
            terminate_process_tree(proc)
        try:
            rc = proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            terminate_process_tree(proc)
            rc = proc.wait(timeout=2.0)
        t_err.join(timeout=1.5)
        if not t_err.is_alive():
            try:
                proc.stderr.close()
            except Exception:
                pass
        stderr_txt = bytes(stderr_buf).decode("utf-8", errors="replace").strip()

    if timed_out[0]:
        raise TimeoutError(f"PCM clipping scan timed out after {timeout_s}s")
    if rc != 0:
        raise RuntimeError(f"PCM clipping decode failed (exit {rc}): {stderr_txt}")
    if parse_err is not None:
        raise parse_err
    return clipped


def analyze_stereo_compatibility(ffmpeg: str, video: Path, timeout_s: float = 1800.0) -> dict[str, Any]:
    """Streaming pure-stdlib stereo phase correlation and mono-sum loss diagnostic (O(1) memory, stripped-FFmpeg safe)."""
    popen_kwargs: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        [ffmpeg, "-v", "error", "-i", str(video), "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
        **popen_kwargs,
    )
    assert proc.stdout is not None and proc.stderr is not None
    stderr_buf = bytearray()
    stderr_max = 128 * 1024

    def _drain_err() -> None:
        try:
            while True:
                ch = proc.stderr.read(65536)
                if not ch:
                    break
                if len(stderr_buf) < stderr_max:
                    stderr_buf.extend(ch[: stderr_max - len(stderr_buf)])
        except Exception:
            pass

    t_err = threading.Thread(target=_drain_err, daemon=True)
    t_err.start()
    timed_out = [False]
    timer: threading.Timer | None = None
    if timeout_s and timeout_s > 0:
        def _kill() -> None:
            timed_out[0] = True
            terminate_process_tree(proc)
        timer = threading.Timer(timeout_s, _kill)
        timer.daemon = True
        timer.start()

    sum_ll = 0.0
    sum_rr = 0.0
    sum_lr = 0.0
    sum_mono_sq = 0.0
    n_frames = 0
    carry = b""
    parse_err: Exception | None = None
    try:
        buf = bytearray()
        riff_hdr = _read_exact(proc.stdout, buf, 12)
        if riff_hdr[:4] != b"RIFF" or riff_hdr[8:12] != b"WAVE":
            raise RuntimeError(f"Invalid WAV RIFF header: {riff_hdr[:12]!r}")
        data_size: int | None = None
        while True:
            ch_hdr = _read_exact(proc.stdout, buf, 8)
            cid = ch_hdr[:4]
            csz = struct.unpack("<I", ch_hdr[4:8])[0]
            if cid == b"data":
                data_size = None if csz >= 0x7FFFFFF0 else csz
                break
            skip = csz + (csz & 1)
            while skip > 0:
                if buf:
                    take = min(skip, len(buf))
                    del buf[:take]
                    skip -= take
                else:
                    raw_s = proc.stdout.read(min(65536, skip))
                    if not raw_s:
                        raise RuntimeError("Unexpected EOF skipping WAV subchunk.")
                    skip -= len(raw_s)

        remaining = data_size
        first_chunk = bytes(buf)
        buf.clear()
        while True:
            if first_chunk:
                chunk = first_chunk
                first_chunk = b""
            else:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
            if remaining is not None:
                if remaining <= 0:
                    break
                if len(chunk) > remaining:
                    chunk = chunk[:remaining]
                remaining -= len(chunk)
            data = carry + chunk
            usable = (len(data) // 4) * 4
            carry = data[usable:]
            if usable == 0:
                continue
            arr = array.array("h")
            arr.frombytes(data[:usable])
            if sys.byteorder != "little":
                arr.byteswap()
            left = arr[0::2]
            right = arr[1::2]
            n_frames += len(left)
            for l_s, r_s in zip(left, right):
                lf = l_s / 32768.0
                rf = r_s / 32768.0
                sum_ll += lf * lf
                sum_rr += rf * rf
                sum_lr += lf * rf
                mf = 0.5 * (lf + rf)
                sum_mono_sq += mf * mf
    except Exception as exc:
        parse_err = exc
    finally:
        if timer is not None:
            timer.cancel()
        try:
            proc.stdout.close()
        except Exception:
            pass
        if proc.poll() is None and timed_out[0]:
            terminate_process_tree(proc)
        try:
            rc = proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            terminate_process_tree(proc)
            rc = proc.wait(timeout=2.0)
        t_err.join(timeout=1.5)
        if not t_err.is_alive():
            try:
                proc.stderr.close()
            except Exception:
                pass

    if timed_out[0]:
        raise TimeoutError(f"Stereo compatibility scan timed out after {timeout_s}s")
    if rc != 0:
        raise RuntimeError(f"Stereo compatibility decode failed (exit {rc}): {bytes(stderr_buf).decode('utf-8', errors='replace').strip()}")
    if parse_err is not None:
        raise parse_err
    if n_frames == 0:
        return {"frames_checked": 0, "stereo_correlation": None, "mono_sum_loss_db": None, "status": "inconclusive_empty"}

    denom = math.sqrt(sum_ll * sum_rr)
    corr = round(sum_lr / denom, 4) if denom > 1e-12 else None
    stereo_energy = 0.5 * (sum_ll + sum_rr)
    if stereo_energy > 1e-12 and sum_mono_sq > 1e-18:
        mono_loss_db = round(10.0 * math.log10(stereo_energy / sum_mono_sq), 2)
    else:
        mono_loss_db = None
    return {
        "frames_checked": n_frames,
        "stereo_correlation": corr,
        "mono_sum_loss_db": mono_loss_db,
        "diagnostic_note": "Positive correlation (> +0.5) and low mono sum loss (< 1.5 dB) indicate mono-safe stereo translation; advisory only.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Specification-driven render acceptance validator.")
    parser.add_argument("video", type=Path, help="Rendered video file")
    parser.add_argument("--ffmpeg-dir", help="Optional directory containing ffmpeg/ffprobe")
    parser.add_argument("--expected-width", type=int)
    parser.add_argument("--expected-height", type=int)
    parser.add_argument("--expected-fps", type=float)
    parser.add_argument("--fps-tolerance", type=float, default=0.05)
    parser.add_argument("--expected-frames", type=int)
    parser.add_argument("--expected-duration", type=float)
    parser.add_argument("--duration-tolerance", type=float, default=0.15)
    parser.add_argument("--expected-vcodec", help="Expected video codec name (e.g. h264)")
    parser.add_argument("--expected-pix-fmt", help="Expected pixel format (e.g. yuv420p)")
    parser.add_argument("--expected-color-space", help="Expected video color space / primaries (e.g. bt709)")
    parser.add_argument("--expected-acodec", help="Expected audio codec (e.g. aac)")
    parser.add_argument("--expected-sample-rate", type=int, help="Expected audio sample rate Hz (e.g. 48000)")
    parser.add_argument("--expected-channels", type=int, help="Expected audio channel count")
    parser.add_argument("--allow-no-audio", action="store_true", help="Do not fail if video has no audio stream")
    parser.add_argument("--allow-silent-audio", action="store_true", help="Do not fail loudness bounds when audio stream is completely silent (-inf LUFS)")
    parser.add_argument("--measure-loudness", action="store_true", help="Measure EBU R128 integrated LUFS & dBTP")
    parser.add_argument("--lufs-min", type=float, help="Fail if integrated LUFS is below this floor")
    parser.add_argument("--lufs-max", type=float, help="Fail if integrated LUFS exceeds this ceiling")
    parser.add_argument("--max-tp", type=float, help="Fail if true peak (dBTP) exceeds this ceiling")
    parser.add_argument("--no-clipping", action="store_true", help="Fail if PCM digital full-scale clipping (>= 32767) occurs")
    parser.add_argument("--check-stereo", action="store_true", help="Measure stereo phase correlation and mono-sum loss (dB)")
    parser.add_argument("--check-black-frames", action="store_true", help="Scan for black frame runs >= --max-black-s")
    parser.add_argument("--max-black-s", type=float, default=0.75, help="Threshold duration for black-frame warnings")
    parser.add_argument("--check-flashes", action="store_true", help="Every-frame luminance scan for white flashes & abrupt spikes")
    parser.add_argument("--white-thresh", type=float, default=242.0, help="Mean luma ceiling flagged as white flash (default 242.0)")
    parser.add_argument("--black-thresh", type=float, default=6.0, help="Mean luma floor flagged as near-black frame (default 6.0)")
    parser.add_argument("--spike-thresh", type=float, default=95.0, help="Frame-to-frame luma jump flagged as abrupt spike (default 95.0)")
    parser.add_argument("--fail-on-flashes", action="store_true", help="Treat detected white flashes under --check-flashes as hard failures")
    parser.add_argument("--check-pacing", action="store_true", help="Measure visual shift rate (MAD) and long static holds")
    parser.add_argument("--pacing-fps", type=float, default=2.0, help="Sampling rate Hz for pacing analysis (default 2.0)")
    parser.add_argument("--pacing-shift-thresh", type=float, default=14.0, help="Mean pixel delta threshold for major visual shift (default 14.0)")
    parser.add_argument("--static-hold-thresh", type=float, default=1.5, help="Low-motion MAD threshold for static holds (default 1.5)")
    parser.add_argument("--static-hold-s", type=float, default=2.0, help="Minimum static-hold duration in seconds (default 2.0)")
    parser.add_argument("--check-silence", action="store_true", help="Scan audio for unexpected silence runs >= --max-silence-s")
    parser.add_argument("--max-silence-s", type=float, default=4.0, help="Long silence threshold in seconds")
    parser.add_argument("--skip-decode", action="store_true", help="Skip full stream decode check")
    parser.add_argument("--no-sha256", action="store_true", help="Skip SHA-256 digest computation")
    parser.add_argument("--timeout", type=float, default=1800.0, help="Per-subprocess execution deadline in seconds (default 1800; 0 requires --allow-no-timeout)")
    parser.add_argument("--allow-no-timeout", action="store_true", help="Explicitly authorize disabling subprocess deadlines when --timeout 0 is set")
    args = parser.parse_args()

    if not math.isfinite(args.timeout) or args.timeout < 0:
        return fail("INVALID_ARGUMENT", f"--timeout must be finite and >= 0, got {args.timeout}")
    if args.timeout == 0 and not args.allow_no_timeout:
        return fail("INVALID_ARGUMENT", "Disabling subprocess timeouts (--timeout 0) requires explicit --allow-no-timeout.")

    if not args.video.exists() or not args.video.is_file():
        return fail("RENDER_NOT_FOUND", f"Missing render file: {args.video}")
    if args.video.stat().st_size == 0:
        return fail("EMPTY_RENDER_FILE", f"Render file is 0 bytes: {args.video}")

    for flag, val, lo, hi in [
        ("white-thresh", args.white_thresh, 0.0, 255.0),
        ("black-thresh", args.black_thresh, 0.0, 255.0),
        ("spike-thresh", args.spike_thresh, 0.1, 255.0),
        ("pacing-fps", args.pacing_fps, 0.1, 120.0),
        ("pacing-shift-thresh", args.pacing_shift_thresh, 0.0, 255.0),
        ("static-hold-thresh", args.static_hold_thresh, 0.0, 255.0),
        ("static-hold-s", args.static_hold_s, 0.1, 3600.0),
        ("max-black-s", args.max_black_s, 0.05, 3600.0),
        ("max-silence-s", args.max_silence_s, 0.05, 3600.0),
    ]:
        if not math.isfinite(val) or val < lo or val > hi:
            return fail("INVALID_ARGUMENT", f"--{flag} must be finite and within [{lo}, {hi}], got {val}")

    try:
        ffprobe = find_bin("ffprobe", args.ffmpeg_dir)
        ffmpeg = find_bin("ffmpeg", args.ffmpeg_dir)
    except FileNotFoundError as exc:
        return fail("MISSING_FFMPEG", str(exc))

    try:
        probe_raw = run_cmd_with_timeout(
            [ffprobe, "-v", "error", "-show_entries",
             "stream=index,codec_type,codec_name,pix_fmt,color_space,color_primaries,color_transfer,color_range,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,sample_rate,channels,bit_rate",
             "-show_entries", "format=duration,size,bit_rate", "-of", "json", str(args.video)],
            timeout_s=args.timeout,
        )
    except TimeoutError as exc:
        return fail("SUBPROCESS_TIMEOUT", str(exc))
    if probe_raw.returncode != 0:
        return fail("CORRUPT_OUTPUT", f"ffprobe failed: {probe_raw.stderr.strip()}")

    info = json.loads(probe_raw.stdout)
    streams = info.get("streams", [])
    fmt = info.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    failures: list[str] = []
    warnings: list[str] = []

    if not v_stream:
        failures.append("No video stream found.")
        fps_actual = 30.0
    else:
        w, h = v_stream.get("width"), v_stream.get("height")
        # F-008: Prefer avg_frame_rate when valid (accurate on VFR where r_frame_rate can be 1000/1), fallback to r_frame_rate
        avg_fps_v = parse_fps(v_stream.get("avg_frame_rate"))
        r_fps_v = parse_fps(v_stream.get("r_frame_rate"))
        fps_actual = avg_fps_v or r_fps_v or 30.0
        if avg_fps_v and r_fps_v and abs(avg_fps_v - r_fps_v) > max(0.05, 0.01 * max(avg_fps_v, r_fps_v)):
            warnings.append(f"Variable frame rate suspected: avg_frame_rate={avg_fps_v:.3f} vs r_frame_rate={r_fps_v:.3f}.")
        if args.expected_width is not None and w != args.expected_width:
            failures.append(f"Width mismatch: got {w}, expected {args.expected_width}")
        if args.expected_height is not None and h != args.expected_height:
            failures.append(f"Height mismatch: got {h}, expected {args.expected_height}")
        if args.expected_fps is not None:
            if fps_actual is None or abs(fps_actual - args.expected_fps) > args.fps_tolerance:
                failures.append(f"FPS mismatch: got {fps_actual:.3f}, expected {args.expected_fps} (+-{args.fps_tolerance})")
        if args.expected_frames is not None:
            nb_raw = v_stream.get("nb_frames")
            if nb_raw is None or not str(nb_raw).isdigit():
                # F-008: WebM/MKV containers often omit header nb_frames; fall back to ffprobe packet count
                sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
                from video_skills.media_utils import count_video_packets_fallback
                nb_raw = count_video_packets_fallback(ffprobe, args.video, timeout_s=args.timeout)
            if str(nb_raw) != str(args.expected_frames):
                failures.append(f"Frame count mismatch: got {nb_raw}, expected {args.expected_frames}")
        if args.expected_vcodec and v_stream.get("codec_name") != args.expected_vcodec:
            failures.append(f"Video codec mismatch: got {v_stream.get('codec_name')}, expected {args.expected_vcodec}")
        if args.expected_pix_fmt and v_stream.get("pix_fmt") != args.expected_pix_fmt:
            failures.append(f"Pixel format mismatch: got {v_stream.get('pix_fmt')}, expected {args.expected_pix_fmt}")
        if args.expected_color_space:
            cs = v_stream.get("color_space")
            cp = v_stream.get("color_primaries")
            ct = v_stream.get("color_transfer")
            if cs != args.expected_color_space or cp != args.expected_color_space or ct != args.expected_color_space:
                failures.append(
                    f"Color space mismatch: got color_space={cs}, color_primaries={cp}, color_transfer={ct}, expected {args.expected_color_space}"
                )

    dur_val = parse_float(fmt.get("duration"))
    v_dur_val = parse_float((v_stream or {}).get("duration"))
    a_dur_val = parse_float((a_stream or {}).get("duration"))

    if args.expected_duration is not None:
        if dur_val is None or abs(dur_val - args.expected_duration) > args.duration_tolerance:
            failures.append(f"Duration mismatch: got {dur_val}s, expected {args.expected_duration}s (+-{args.duration_tolerance}s)")

    if v_dur_val is not None and a_dur_val is not None and (a_dur_val - v_dur_val) > 0.05:
        warnings.append(
            f"Audio stream ({a_dur_val:.3f}s) exceeds video stream ({v_dur_val:.3f}s) by {a_dur_val - v_dur_val:.3f}s "
            f"(possible AAC priming overrun; consider finalizing with -t <exact_dur> -shortest)."
        )

    if not a_stream:
        if args.allow_no_audio:
            warnings.append("Video contains no audio stream (permitted by --allow-no-audio).")
        else:
            failures.append("No audio stream found (pass --allow-no-audio for intentionally silent deliverables).")
    else:
        if args.expected_acodec and a_stream.get("codec_name") != args.expected_acodec:
            failures.append(f"Audio codec mismatch: got {a_stream.get('codec_name')}, expected {args.expected_acodec}")
        if args.expected_sample_rate is not None and str(a_stream.get("sample_rate")) != str(args.expected_sample_rate):
            failures.append(f"Audio sample rate mismatch: got {a_stream.get('sample_rate')}, expected {args.expected_sample_rate}")
        if args.expected_channels is not None and str(a_stream.get("channels")) != str(args.expected_channels):
            failures.append(f"Audio channels mismatch: got {a_stream.get('channels')}, expected {args.expected_channels}")

    need_loudness = args.measure_loudness or any(x is not None for x in (args.lufs_min, args.lufs_max, args.max_tp))
    has_loudness_bounds = any(x is not None for x in (args.lufs_min, args.lufs_max, args.max_tp))
    loudness = None
    if need_loudness and a_stream:
        try:
            ln_res = run_cmd_with_timeout(
                [ffmpeg, "-i", str(args.video), "-vn", "-af", "loudnorm=I=-16:TP=-1.0:LRA=11:print_format=json", "-f", "null", "-"],
                timeout_s=args.timeout,
            )
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        m = re.findall(r"\{[\s\S]*?\}", ln_res.stderr)
        if not m:
            failures.append("Loudness measurement failed to return JSON telemetry.")
        else:
            raw_ln = json.loads(m[-1])
            # Separate actual delivered file loudness (input_*) from FFmpeg loudnorm's hypothetical target preview (output_*)
            # so downstream callers never misreport simulated output_i as the delivered MP4's real loudness.
            sim_keys = ("output_i", "output_tp", "output_lra", "output_thresh", "target_offset")
            sim_preview = {k: raw_ln[k] for k in sim_keys if k in raw_ln}
            loudness = {k: v for k, v in raw_ln.items() if k not in sim_keys}
            loudness["loudnorm_simulated_preview"] = sim_preview
            loudness["measurement_note"] = (
                "Actual delivered file loudness is input_i / measured_integrated_lufs and input_tp / measured_true_peak_dbtp. "
                "Never report loudnorm_simulated_preview.output_i as the file's real loudness."
            )
            try:
                in_i = float(raw_ln["input_i"])
                in_tp = float(raw_ln["input_tp"])
                in_lra = float(raw_ln["input_lra"]) if "input_lra" in raw_ln else float("nan")
                loudness["measured_integrated_lufs"] = round(in_i, 2) if math.isfinite(in_i) else None
                loudness["measured_true_peak_dbtp"] = round(in_tp, 2) if math.isfinite(in_tp) else None
                loudness["measured_lra_lu"] = round(in_lra, 2) if math.isfinite(in_lra) else None
                if not (math.isfinite(in_i) and math.isfinite(in_tp)):
                    if has_loudness_bounds and not args.allow_silent_audio:
                        failures.append(
                            f"Render audio track is silent/non-finite (input_i={raw_ln.get('input_i')}, "
                            f"input_tp={raw_ln.get('input_tp')}), failing explicit loudness constraints "
                            f"(pass --allow-silent-audio to permit silent audio)."
                        )
                    else:
                        warnings.append("Loudness metrics are non-finite (render audio track may be silent).")
                else:
                    if args.lufs_min is not None and in_i < args.lufs_min:
                        failures.append(f"Integrated loudness {in_i} LUFS is below minimum {args.lufs_min} LUFS.")
                    if args.lufs_max is not None and in_i > args.lufs_max:
                        failures.append(f"Integrated loudness {in_i} LUFS exceeds maximum {args.lufs_max} LUFS.")
                    if args.max_tp is not None and in_tp > args.max_tp:
                        failures.append(f"True peak {in_tp} dBTP exceeds ceiling {args.max_tp} dBTP.")
                    if args.lufs_min is None and in_i < -26.0:
                        warnings.append(
                            f"Delivered integrated loudness is very quiet ({in_i:.2f} LUFS < -26.0 LUFS); "
                            f"verify intentionality or apply two-pass mastering before delivery."
                        )
            except (KeyError, ValueError, TypeError) as exc:
                failures.append(f"Malformed loudnorm fields: {exc}")

    clipped_samples = None
    if args.no_clipping and a_stream:
        try:
            clipped_samples = count_pcm_clipped_samples(ffmpeg, args.video, timeout_s=args.timeout)
            if clipped_samples > 0:
                failures.append(f"Digital full-scale audio clipping detected: {clipped_samples} clipped samples.")
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        except Exception as exc:
            failures.append(f"Audio clipping scan failed: {exc}")

    stereo_audit = None
    if args.check_stereo and a_stream:
        try:
            src_ch = int(a_stream.get("channels") or 0)
            if src_ch == 1:
                stereo_audit = {
                    "source_channels": 1,
                    "status": "mono_source",
                    "stereo_correlation": None,
                    "mono_sum_loss_db": 0.0,
                    "diagnostic_note": "Audio stream is mono (1 channel); stereo phase correlation is not applicable and mono-sum loss is 0.0 dB.",
                }
            else:
                stereo_audit = analyze_stereo_compatibility(ffmpeg, args.video, timeout_s=args.timeout)
                stereo_audit["source_channels"] = src_ch or None
                sc = stereo_audit.get("stereo_correlation")
                ml = stereo_audit.get("mono_sum_loss_db")
                if sc is not None and sc < 0.0:
                    warnings.append(f"Negative stereo phase correlation ({sc:+.3f}); mono playback may suffer severe phase cancellation.")
                if ml is not None and ml > 3.0:
                    warnings.append(f"High mono-sum loudness loss ({ml:.2f} dB > 3.0 dB); check wide/phase-inverted layers on phone speakers.")
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        except Exception as exc:
            failures.append(f"Stereo compatibility scan failed: {exc}")

    black_runs = None
    flash_audit = None
    pacing_audit = None
    if v_stream and (args.check_black_frames or args.check_flashes or args.check_pacing):
        try:
            black_runs, flash_audit, pacing_audit = analyze_video_visual_metrics(
                ffmpeg=ffmpeg,
                video=args.video,
                fps=fps_actual or 30.0,
                check_black=args.check_black_frames,
                max_black_s=args.max_black_s,
                check_flashes=args.check_flashes,
                white_thresh=args.white_thresh,
                black_thresh=args.black_thresh,
                spike_thresh=args.spike_thresh,
                check_pacing=args.check_pacing,
                pacing_fps=args.pacing_fps,
                pacing_shift_thresh=args.pacing_shift_thresh,
                static_hold_thresh=args.static_hold_thresh,
                static_hold_s=args.static_hold_s,
                timeout_s=args.timeout,
            )
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        except Exception as exc:
            failures.append(f"Visual luminance/pacing scan failed: {exc}")
        if black_runs:
            warnings.append(f"Detected {len(black_runs)} dark/black interval(s) >= {args.max_black_s}s; verify intentionality visually.")
        if flash_audit:
            wf_cnt = flash_audit["white_flash_count"]
            sp_cnt = flash_audit["abrupt_spike_count"]
            if wf_cnt > 0:
                msg = f"Detected {wf_cnt} white-flash frame(s) (mean luma >= {args.white_thresh}); inspect frames visually."
                if args.fail_on_flashes:
                    failures.append(msg)
                else:
                    warnings.append(msg)
            if sp_cnt > 0:
                warnings.append(f"Detected {sp_cnt} abrupt frame-to-frame luminance spike(s) (|delta| >= {args.spike_thresh}).")
        if pacing_audit and pacing_audit["static_hold_ratio"] > 0.25:
            warnings.append(
                f"Elevated static-hold ratio ({pacing_audit['static_hold_ratio'] * 100:.1f}% of duration in >= {args.static_hold_s}s low-motion holds); verify intentionality for genre."
            )

    silence_runs = None
    if args.check_silence and a_stream:
        try:
            silence_runs = detect_long_silences(ffmpeg, args.video, args.max_silence_s, timeout_s=args.timeout)
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        if silence_runs:
            warnings.append(f"Detected {len(silence_runs)} audio silence interval(s) >= {args.max_silence_s}s.")

    decode_ok = None
    if not args.skip_decode:
        try:
            dec = run_cmd_with_timeout(
                [ffmpeg, "-v", "error", "-i", str(args.video), "-c:v", "rawvideo", "-c:a", "pcm_s16le", "-f", "null", "-"],
                timeout_s=args.timeout,
            )
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        decode_ok = dec.returncode == 0
        if not decode_ok:
            failures.append(f"Full stream decode failed: {dec.stderr.strip()}")

    sha256 = None if args.no_sha256 else compute_sha256(args.video)

    result = {
        "ok": len(failures) == 0,
        "video": str(args.video),
        "sha256": sha256,
        "format": fmt,
        "video_duration_s": round(v_dur_val, 6) if v_dur_val is not None else None,
        "audio_duration_s": round(a_dur_val, 6) if a_dur_val is not None else None,
        "video_stream": v_stream,
        "audio_stream": a_stream,
        "loudness": loudness,
        "clipped_samples": clipped_samples,
        "stereo_audit": stereo_audit,
        "black_frame_runs": black_runs,
        "flash_audit": flash_audit,
        "pacing_audit": pacing_audit,
        "silence_runs": silence_runs,
        "full_decode_passed": decode_ok,
        "visual_quality_verified": False,
        "verification_note": "Stream decode, flash, pacing & loudness metrics prove technical telemetry only; visually inspect QA stills and encoded-MP4 playback.",
        "warnings": warnings,
        "failures": failures,
    }
    print(json.dumps(result, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
