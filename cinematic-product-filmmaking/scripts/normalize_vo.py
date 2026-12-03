#!/usr/bin/env python3
"""Hardened non-destructive audio inspector, edge-silence trimmer, and two-pass LUFS normalizer.

Safety guarantees:
  - Non-destructive by default: refuses to overwrite destination files unless --overwrite is passed.
  - Rejects path collisions (input file == output file or backup file) before running.
  - Stages every output via an atomic temp file before os.replace().
  - Accepts any FFmpeg-decodable audio input (16/24/32-bit WAV, FLAC, M4A, MP3, OGG, etc.) by decoding
    to safe PCM for RMS/edge inspection rather than assuming 16-bit WAV headers.
  - Detects silent/empty/corrupted inputs cleanly and rejects non-finite loudnorm metrics.
  - Configurable channels ('keep', '1', '2'), target LUFS, and true-peak ceiling.

Dependencies: Python 3.10+, ffmpeg/ffprobe (PATH, --ffmpeg-dir, or local @remotion/compositor-*).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any


SUPPORTED_EXTS = {".wav", ".flac", ".m4a", ".mp3", ".ogg", ".aac", ".opus", ".aiff"}


def fail(code: str, message: str, detail: Any = None, exit_code: int = 1) -> int:
    payload: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
    if detail is not None:
        payload["error"]["detail"] = detail
    print(json.dumps(payload, indent=2), file=sys.stderr)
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
    raise FileNotFoundError(f"{exe} binary not found. Provide on PATH or via --ffmpeg-dir.")


def decode_for_inspection(ffmpeg: str, src: Path, inspect_sr: int = 16000) -> tuple[list[int], int]:
    """Decode any audio file safely to mono 16-bit PCM in memory/temp for silence & validity checks."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_wav = Path(tmp) / "inspect.wav"
        res = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-v", "error", "-i", str(src), "-vn", "-ar", str(inspect_sr), "-ac", "1", "-c:a", "pcm_s16le", str(tmp_wav)],
            capture_output=True, text=True,
        )
        if res.returncode != 0 or not tmp_wav.exists() or tmp_wav.stat().st_size == 0:
            raise RuntimeError(f"Audio decode failed for {src}: {res.stderr.strip()}")
        with wave.open(str(tmp_wav), "rb") as w:
            n, sr, sw = w.getnframes(), w.getframerate(), w.getsampwidth()
            if n == 0 or sr <= 0 or sw != 2:
                raise ValueError(f"Empty or unreadable decoded audio in {src} (n={n}, sr={sr}, sw={sw})")
            raw = w.readframes(n)
    samples = list(struct.unpack(f"<{n}h", raw))
    return samples, sr


def probe_source_audio(ffprobe: str, src: Path) -> dict:
    res = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_name,sample_rate,channels,bits_per_sample",
         "-show_entries", "format=duration", "-of", "json", str(src)],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {src}: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    streams = data.get("streams") or []
    if not streams:
        raise ValueError(f"No audio stream found in {src}")
    a = streams[0]
    dur_raw = (data.get("format") or {}).get("duration")
    dur = float(dur_raw) if dur_raw is not None else 0.0
    if not math.isfinite(dur) or dur <= 0:
        raise ValueError(f"Invalid audio duration ({dur_raw}) in {src}")
    return {
        "codec": a.get("codec_name"),
        "sample_rate": int(a.get("sample_rate") or 48000),
        "channels": int(a.get("channels") or 1),
        "duration_s": dur,
    }


def analyze_activity(samples: list[int], sr: int, silence_db: float) -> tuple[bool, float, float, float]:
    total = len(samples) / sr
    if not samples:
        return True, 0.0, 0.0, total
    peak = max(abs(x) for x in samples) / 32768.0
    rms = math.sqrt(sum(x * x for x in samples) / len(samples)) / 32768.0
    if peak < 1e-6 or rms < 1e-6:
        return True, 0.0, total, total
    win = max(1, int(sr * 0.01))
    thr = 10 ** (silence_db / 20.0)
    active = [
        i * 0.01
        for i, pos in enumerate(range(0, len(samples) - win + 1, win))
        if math.sqrt(sum(x * x for x in samples[pos:pos + win]) / win) / 32768.0 > thr
    ]
    if not active:
        return True, 0.0, total, total
    return False, active[0], min(total, active[-1] + 0.01), total


def parse_loudnorm_json(stderr_text: str, src: Path) -> dict[str, Any]:
    matches = re.findall(r"\{[\s\S]*?\}", stderr_text)
    if not matches:
        raise RuntimeError(f"loudnorm measurement produced no JSON block for {src}: {stderr_text.strip()}")
    data = json.loads(matches[-1])
    numeric_keys = ("input_i", "input_tp", "input_lra", "input_thresh", "output_i", "output_tp", "target_offset")
    parsed: dict[str, Any] = dict(data)
    for k in numeric_keys:
        if k not in data:
            raise RuntimeError(f"loudnorm JSON missing '{k}' for {src}")
        val = float(data[k])
        if not math.isfinite(val):
            raise ValueError(f"Non-finite loudnorm metric '{k}={data[k]}' for {src} (likely digital silence).")
        parsed[k] = val
    return parsed


def measure_loudnorm(ffmpeg: str, src: Path, ss: float, to_t: float, target_i: float, target_tp: float) -> dict[str, Any]:
    cmd = [
        ffmpeg, "-hide_banner", "-ss", f"{ss:.4f}", "-to", f"{to_t:.4f}", "-i", str(src),
        "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA=11:print_format=json",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg loudnorm measurement exited {res.returncode} for {src}: {res.stderr.strip()}")
    return parse_loudnorm_json(res.stderr, src)


def apply_micro_fades_and_stats(path: Path, fade_in_s: float = 0.012, fade_out_s: float = 0.04) -> dict:
    with wave.open(str(path), "rb") as w:
        params = w.getparams()
        raw = w.readframes(params.nframes)
    ch = params.nchannels
    s = list(struct.unpack(f"<{params.nframes * ch}h", raw))
    fi_frames = min(int(fade_in_s * params.framerate), params.nframes)
    fo_frames = min(int(fade_out_s * params.framerate), params.nframes)
    for f in range(fi_frames):
        gain = f / max(1, fi_frames)
        for c in range(ch):
            s[f * ch + c] = int(s[f * ch + c] * gain)
    for f in range(fo_frames):
        frame_idx = params.nframes - 1 - f
        gain = f / max(1, fo_frames)
        for c in range(ch):
            s[frame_idx * ch + c] = int(s[frame_idx * ch + c] * gain)

    with wave.open(str(path), "wb") as out:
        out.setparams(params)
        out.writeframes(struct.pack(f"<{len(s)}h", *s))

    peak = max((abs(x) for x in s), default=0) / 32768.0
    rms = math.sqrt(sum(x * x for x in s) / max(1, len(s))) / 32768.0
    clipped = sum(1 for x in s if abs(x) >= 32767)
    return {
        "duration_s": round(params.nframes / params.framerate, 3),
        "sample_rate": params.framerate,
        "channels": ch,
        "peak_dbfs": round(20 * math.log10(max(peak, 1e-9)), 2),
        "rms_dbfs": round(20 * math.log10(max(rms, 1e-9)), 2),
        "clipped_samples": clipped,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Non-destructive VO trim & two-pass loudness normalizer.")
    parser.add_argument("input_dir", type=Path, help="Folder containing source audio files")
    parser.add_argument("output_dir", type=Path, help="Destination folder for normalized .wav files")
    parser.add_argument("--backup-dir", type=Path, help="Optional backup folder for untouched originals")
    parser.add_argument("--ffmpeg-dir", help="Optional FFmpeg binary directory")
    parser.add_argument("--extensions", nargs="*", default=[".wav"], help="Input extensions to process (default: .wav)")
    parser.add_argument("--target-lufs", type=float, default=-16.0, help="Target integrated LUFS (default -16.0)")
    parser.add_argument("--target-tp", type=float, default=-1.5, help="Target true peak dBTP (default -1.5)")
    parser.add_argument("--sample-rate", type=int, default=48000, help="Output sample rate Hz (default 48000)")
    parser.add_argument("--channels", choices=["1", "2", "keep"], default="1", help="Output channels: 1, 2, or keep (default 1)")
    parser.add_argument("--silence-db", type=float, default=-45.0, help="Active speech threshold dB (default -45.0)")
    parser.add_argument("--pad-head", type=float, default=0.04, help="Safety head padding s (default 0.04)")
    parser.add_argument("--pad-tail", type=float, default=0.09, help="Safety tail padding s (default 0.09)")
    parser.add_argument("--lufs-tolerance", type=float, default=1.5, help="Allowed |achieved_lufs - target| tolerance in LU (default 1.5)")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting pre-existing output files (not input files)")
    parser.add_argument("--allow-silent", action="store_true", help="Skip silent inputs with structured warning instead of failing")
    args = parser.parse_args()

    for label, v in [("target-lufs", args.target_lufs), ("target-tp", args.target_tp), ("silence-db", args.silence_db), ("pad-head", args.pad_head), ("pad-tail", args.pad_tail)]:
        if not math.isfinite(v):
            return fail("INVALID_ARGUMENT", f"--{label} must be finite, got {v}")
    if args.sample_rate < 8000 or args.pad_head < 0 or args.pad_tail < 0:
        return fail("INVALID_ARGUMENT", "Invalid sample-rate or negative padding.")
    if not args.input_dir.exists() or not args.input_dir.is_dir():
        return fail("INPUT_DIR_NOT_FOUND", f"Input directory does not exist: {args.input_dir}")

    if args.input_dir.resolve() == args.output_dir.resolve():
        return fail("PATH_COLLISION", "input_dir and output_dir must be different directories to protect originals.")
    if args.backup_dir and args.backup_dir.resolve() in (args.input_dir.resolve(), args.output_dir.resolve()):
        return fail("PATH_COLLISION", "backup_dir must be separate from input_dir and output_dir.")

    exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in args.extensions}
    invalid_exts = exts - SUPPORTED_EXTS
    if invalid_exts:
        return fail("UNSUPPORTED_EXTENSION", f"Unsupported extensions: {sorted(invalid_exts)}")

    files = sorted(p for p in args.input_dir.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not files:
        return fail("NO_INPUT_FILES", f"No matching audio files ({sorted(exts)}) found in {args.input_dir}")

    try:
        ffmpeg = find_bin("ffmpeg", args.ffmpeg_dir)
        ffprobe = find_bin("ffprobe", args.ffmpeg_dir)
    except FileNotFoundError as exc:
        return fail("MISSING_FFMPEG", str(exc))

    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.backup_dir:
        args.backup_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    for src in files:
        dst = args.output_dir / f"{src.stem}.wav"
        if dst.resolve() == src.resolve():
            return fail("PATH_COLLISION", f"Destination resolves to source file: {dst}")
        if dst.exists() and not args.overwrite:
            return fail(
                "DESTINATION_EXISTS",
                f"Refusing to overwrite pre-existing file without --overwrite: {dst}",
                {"file": str(dst)},
            )

        if args.backup_dir:
            bkp = args.backup_dir / src.name
            if not bkp.exists() or args.overwrite:
                shutil.copy2(src, bkp)

        try:
            meta = probe_source_audio(ffprobe, src)
            samples, inspect_sr = decode_for_inspection(ffmpeg, src)
            is_silent, first, last, raw_dur = analyze_activity(samples, inspect_sr, args.silence_db)
        except Exception as exc:
            return fail("CORRUPT_OR_UNREADABLE_AUDIO", str(exc), {"file": str(src)})

        if is_silent:
            if args.allow_silent:
                results.append({"file": src.name, "status": "skipped_silent", "raw_duration_s": round(raw_dur, 3), "warning": "Track contains only silence."})
                continue
            return fail("SILENT_AUDIO", f"Audio file is effectively silent (cannot run linear LUFS normalization): {src}")

        out_ch = str(meta["channels"]) if args.channels == "keep" else args.channels
        ss = max(0.0, first - args.pad_head) if first > 0.06 else 0.0
        to_t = min(raw_dur, last + args.pad_tail)

        try:
            pass1 = measure_loudnorm(ffmpeg, src, ss, to_t, args.target_lufs, args.target_tp)
            flt = (
                f"loudnorm=I={args.target_lufs}:TP={args.target_tp}:LRA=11:linear=true:"
                f"measured_I={pass1['input_i']}:measured_TP={pass1['input_tp']}:"
                f"measured_LRA={pass1['input_lra']}:measured_thresh={pass1['input_thresh']}:"
                f"offset={pass1['target_offset']}:print_format=json"
            )
            fd, tmp_name = tempfile.mkstemp(prefix=".norm_", suffix=".wav", dir=str(args.output_dir))
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                p2 = subprocess.run(
                    [ffmpeg, "-y", "-hide_banner", "-ss", f"{ss:.4f}", "-to", f"{to_t:.4f}", "-i", str(src),
                     "-af", flt, "-ar", str(args.sample_rate), "-ac", out_ch, "-c:a", "pcm_s16le", str(tmp_path)],
                    capture_output=True, text=True,
                )
                if p2.returncode != 0:
                    raise RuntimeError(f"Pass-2 encode failed: {p2.stderr.strip()}")
                pass2_stats = parse_loudnorm_json(p2.stderr, tmp_path)
                post = apply_micro_fades_and_stats(tmp_path)
                verify_ln = measure_loudnorm(ffmpeg, tmp_path, 0.0, max(0.1, post["duration_s"] + 1.0), args.target_lufs, args.target_tp)

                achieved_lufs = float(verify_ln["input_i"])
                achieved_tp = float(verify_ln["input_tp"])
                if abs(achieved_lufs - args.target_lufs) > args.lufs_tolerance:
                    raise RuntimeError(
                        f"Achieved loudness {achieved_lufs} LUFS deviates from target {args.target_lufs} LUFS beyond tolerance ({args.lufs_tolerance} LU)."
                    )
                if achieved_tp > args.target_tp + 0.3:
                    raise RuntimeError(f"Achieved true peak {achieved_tp} dBTP exceeds ceiling {args.target_tp} dBTP.")

                os.replace(tmp_path, dst)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
        except Exception as exc:
            return fail("NORMALIZATION_FAILED", str(exc), {"file": str(src)})

        results.append({
            "file": src.name,
            "output": dst.name,
            "status": "normalized",
            "normalization_mode": pass2_stats.get("normalization_type", "unknown"),
            "raw_duration_s": round(raw_dur, 3),
            "speech_window_s": [round(first, 3), round(last, 3)],
            "raw_lufs": round(float(pass1["input_i"]), 2),
            "out_lufs": round(achieved_lufs, 2),
            "out_tp_dbtp": round(achieved_tp, 2),
            **post,
        })

    print(json.dumps({"ok": True, "processed": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
