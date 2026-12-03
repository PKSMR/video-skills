#!/usr/bin/env python3
"""Specification-driven post-render delivery verification utility.

Checks:
  - Video dimensions, frame rate (fractional & integer), frame count, duration tolerance, codec, pix_fmt
  - Audio presence (configurable via --allow-no-audio), codec, sample rate, channel count
  - EBU R128 integrated LUFS range, true-peak ceiling, and decoded PCM peak clipping detection
  - Strict full stream decode (-v error) compatible with minimal/stripped Remotion FFmpeg builds
  - Optional black-frame run detection (raw gray8 stream pipe) and unexpected long silence detection
  - Deterministic SHA-256 checksum

NOTE: Successful decode and metadata compliance NEVER certify aesthetic visual quality; visual QA
still requires checking boundary/midpoint stills and real playback.

Dependencies: Python 3.10+, ffprobe/ffmpeg (PATH, --ffmpeg-dir, or local @remotion/compositor-*).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any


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


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_png_stream_mean_luma(stream) -> Any:
    """Yield mean grayscale luminance per frame from an FFmpeg image2pipe PNG stream (works without rawvideo muxer)."""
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
            yield sum(recon) / max(1, len(recon))
        else:
            total = sum((recon[i] * 77 + recon[i + 1] * 150 + recon[i + 2] * 29) >> 8 for i in range(0, len(recon), bpp))
            yield total / max(1, width * height)


def detect_black_runs(ffmpeg: str, video: Path, fps: float, luma_thresh: float = 16.0, min_black_s: float = 0.5) -> list[dict]:
    """Remotion-FFmpeg-safe black run detector via lightweight 64x36 image2pipe PNG stream."""
    proc = subprocess.Popen(
        [ffmpeg, "-v", "error", "-i", str(video), "-vf", "scale=64:36", "-an", "-f", "image2pipe", "-c:v", "png", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    runs: list[dict] = []
    run_start: float | None = None
    idx = 0
    try:
        for mean_y in read_png_stream_mean_luma(proc.stdout):
            t = idx / fps
            if mean_y <= luma_thresh:
                if run_start is None:
                    run_start = t
            else:
                if run_start is not None:
                    dur = t - run_start
                    if dur >= min_black_s:
                        runs.append({"start_s": round(run_start, 3), "end_s": round(t, 3), "duration_s": round(dur, 3)})
                    run_start = None
            idx += 1
        if run_start is not None:
            t = idx / fps
            dur = t - run_start
            if dur >= min_black_s:
                runs.append({"start_s": round(run_start, 3), "end_s": round(t, 3), "duration_s": round(dur, 3)})
    finally:
        proc.stdout.close()
        proc.stderr.close()
        proc.wait()
    return runs


def detect_long_silences(ffmpeg: str, video: Path, max_silence_s: float) -> list[dict]:
    res = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(video), "-vn", "-af", f"silencedetect=noise=-50dB:d={max_silence_s}", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    events: list[dict] = []
    for line in res.stderr.splitlines():
        ms = re.search(r"silence_start:\s*([0-9.]+)", line)
        me = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if ms:
            events.append({"silence_start_s": float(ms.group(1))})
        elif me and events:
            events[-1]["silence_end_s"] = float(me.group(1))
            events[-1]["silence_duration_s"] = float(me.group(2))
    return events


def count_pcm_clipped_samples(ffmpeg: str, video: Path) -> int:
    proc = subprocess.Popen(
        [ffmpeg, "-v", "error", "-i", str(video), "-vn", "-c:a", "pcm_s16le", "-f", "wav", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    clipped = 0
    header = bytearray()
    past_data = False
    try:
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                break
            if not past_data:
                header.extend(chunk)
                idx = header.find(b"data")
                if idx == -1 or len(header) < idx + 8:
                    continue
                chunk = bytes(header[idx + 8:])
                header.clear()
                past_data = True
            rem = len(chunk) % 2
            if rem:
                chunk = chunk[:-rem]
            if chunk:
                samples = struct.unpack(f"<{len(chunk) // 2}h", chunk)
                clipped += sum(1 for s in samples if s >= 32767 or s <= -32767)
    finally:
        proc.stdout.close()
        proc.stderr.close()
        proc.wait()
    return clipped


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
    parser.add_argument("--expected-acodec", help="Expected audio codec (e.g. aac)")
    parser.add_argument("--expected-sample-rate", type=int, help="Expected audio sample rate Hz (e.g. 48000)")
    parser.add_argument("--expected-channels", type=int, help="Expected audio channel count")
    parser.add_argument("--allow-no-audio", action="store_true", help="Do not fail if video has no audio stream")
    parser.add_argument("--measure-loudness", action="store_true", help="Measure EBU R128 integrated LUFS & dBTP")
    parser.add_argument("--lufs-min", type=float, help="Fail if integrated LUFS is below this floor")
    parser.add_argument("--lufs-max", type=float, help="Fail if integrated LUFS exceeds this ceiling")
    parser.add_argument("--max-tp", type=float, help="Fail if true peak (dBTP) exceeds this ceiling")
    parser.add_argument("--no-clipping", action="store_true", help="Fail if PCM digital full-scale clipping (>= 32767) occurs")
    parser.add_argument("--check-black-frames", action="store_true", help="Scan for black frame runs >= --max-black-s")
    parser.add_argument("--max-black-s", type=float, default=0.75, help="Threshold duration for black-frame warnings/failures")
    parser.add_argument("--check-silence", action="store_true", help="Scan audio for unexpected silence runs >= --max-silence-s")
    parser.add_argument("--max-silence-s", type=float, default=4.0, help="Long silence threshold in seconds")
    parser.add_argument("--skip-decode", action="store_true", help="Skip full stream decode check")
    parser.add_argument("--no-sha256", action="store_true", help="Skip SHA-256 digest computation")
    args = parser.parse_args()

    if not args.video.exists() or not args.video.is_file():
        return fail("RENDER_NOT_FOUND", f"Missing render file: {args.video}")
    if args.video.stat().st_size == 0:
        return fail("EMPTY_RENDER_FILE", f"Render file is 0 bytes: {args.video}")

    try:
        ffprobe = find_bin("ffprobe", args.ffmpeg_dir)
        ffmpeg = find_bin("ffmpeg", args.ffmpeg_dir)
    except FileNotFoundError as exc:
        return fail("MISSING_FFMPEG", str(exc))

    probe_raw = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries",
         "stream=index,codec_type,codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate,nb_frames,sample_rate,channels,bit_rate",
         "-show_entries", "format=duration,size,bit_rate", "-of", "json", str(args.video)],
        capture_output=True, text=True,
    )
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
        fps_actual = parse_fps(v_stream.get("r_frame_rate")) or parse_fps(v_stream.get("avg_frame_rate")) or 30.0
        if args.expected_width is not None and w != args.expected_width:
            failures.append(f"Width mismatch: got {w}, expected {args.expected_width}")
        if args.expected_height is not None and h != args.expected_height:
            failures.append(f"Height mismatch: got {h}, expected {args.expected_height}")
        if args.expected_fps is not None:
            if fps_actual is None or abs(fps_actual - args.expected_fps) > args.fps_tolerance:
                failures.append(f"FPS mismatch: got {fps_actual:.3f}, expected {args.expected_fps} (+-{args.fps_tolerance})")
        if args.expected_frames is not None and str(v_stream.get("nb_frames")) != str(args.expected_frames):
            failures.append(f"Frame count mismatch: got {v_stream.get('nb_frames')}, expected {args.expected_frames}")
        if args.expected_vcodec and v_stream.get("codec_name") != args.expected_vcodec:
            failures.append(f"Video codec mismatch: got {v_stream.get('codec_name')}, expected {args.expected_vcodec}")
        if args.expected_pix_fmt and v_stream.get("pix_fmt") != args.expected_pix_fmt:
            failures.append(f"Pixel format mismatch: got {v_stream.get('pix_fmt')}, expected {args.expected_pix_fmt}")

    dur_raw = fmt.get("duration")
    dur_val = float(dur_raw) if dur_raw is not None else None
    if args.expected_duration is not None:
        if dur_val is None or not math.isfinite(dur_val) or abs(dur_val - args.expected_duration) > args.duration_tolerance:
            failures.append(f"Duration mismatch: got {dur_val}s, expected {args.expected_duration}s (+-{args.duration_tolerance}s)")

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
    loudness = None
    if need_loudness and a_stream:
        ln_res = subprocess.run(
            [ffmpeg, "-i", str(args.video), "-vn", "-af", "loudnorm=I=-16:TP=-1.0:LRA=11:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        m = re.findall(r"\{[\s\S]*?\}", ln_res.stderr)
        if not m:
            failures.append("Loudness measurement failed to return JSON telemetry.")
        else:
            loudness = json.loads(m[-1])
            try:
                in_i = float(loudness["input_i"])
                in_tp = float(loudness["input_tp"])
                if not (math.isfinite(in_i) and math.isfinite(in_tp)):
                    warnings.append("Loudness metrics are non-finite (render audio track may be silent).")
                else:
                    if args.lufs_min is not None and in_i < args.lufs_min:
                        failures.append(f"Integrated loudness {in_i} LUFS is below minimum {args.lufs_min} LUFS.")
                    if args.lufs_max is not None and in_i > args.lufs_max:
                        failures.append(f"Integrated loudness {in_i} LUFS exceeds maximum {args.lufs_max} LUFS.")
                    if args.max_tp is not None and in_tp > args.max_tp:
                        failures.append(f"True peak {in_tp} dBTP exceeds ceiling {args.max_tp} dBTP.")
            except (KeyError, ValueError, TypeError) as exc:
                failures.append(f"Malformed loudnorm fields: {exc}")

    clipped_samples = None
    if args.no_clipping and a_stream:
        clipped_samples = count_pcm_clipped_samples(ffmpeg, args.video)
        if clipped_samples > 0:
            failures.append(f"Digital full-scale audio clipping detected: {clipped_samples} clipped samples.")

    black_runs = None
    if args.check_black_frames and v_stream:
        black_runs = detect_black_runs(ffmpeg, args.video, fps_actual or 30.0, min_black_s=args.max_black_s)
        if black_runs:
            warnings.append(f"Detected {len(black_runs)} dark/black interval(s) >= {args.max_black_s}s; verify intentionality visually.")

    silence_runs = None
    if args.check_silence and a_stream:
        silence_runs = detect_long_silences(ffmpeg, args.video, args.max_silence_s)
        if silence_runs:
            warnings.append(f"Detected {len(silence_runs)} audio silence interval(s) >= {args.max_silence_s}s.")

    decode_ok = None
    if not args.skip_decode:
        dec = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(args.video), "-c:v", "rawvideo", "-c:a", "pcm_s16le", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        decode_ok = dec.returncode == 0
        if not decode_ok:
            failures.append(f"Full stream decode failed: {dec.stderr.strip()}")

    sha256 = None if args.no_sha256 else compute_sha256(args.video)

    result = {
        "ok": len(failures) == 0,
        "video": str(args.video),
        "sha256": sha256,
        "format": fmt,
        "video_stream": v_stream,
        "audio_stream": a_stream,
        "loudness": loudness,
        "clipped_samples": clipped_samples,
        "black_frame_runs": black_runs,
        "silence_runs": silence_runs,
        "full_decode_passed": decode_ok,
        "visual_quality_verified": False,
        "verification_note": "Stream decode & loudness passing proves technical integrity only; visually inspect boundary/content stills.",
        "warnings": warnings,
        "failures": failures,
    }
    print(json.dumps(result, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
