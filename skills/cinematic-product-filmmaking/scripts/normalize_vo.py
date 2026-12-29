#!/usr/bin/env python3
"""Hardened non-destructive audio inspector, edge-silence trimmer, optional pause capper, and two-pass LUFS normalizer.

Safety guarantees:
  - Non-destructive by default: refuses to overwrite destination files unless --overwrite is passed.
  - Rejects path collisions (input file == output file or backup file) before running.
  - Stages every output via an atomic temp file before os.replace().
  - Accepts any FFmpeg-decodable audio input (16/24/32-bit WAV, FLAC, M4A, MP3, OGG, etc.) by decoding
    to safe PCM for RMS/edge inspection rather than assuming 16-bit WAV headers.
  - Detects silent/empty/corrupted inputs cleanly and rejects non-finite loudnorm metrics.
  - Optional breath-safe internal pause capping (--max-internal-pause, pure Python PCM, works on stripped FFmpeg).
  - Optional bounded formant-preserving pacing adjustment (--tempo in [0.85, 1.25], requires full FFmpeg librubberband).
  - Configurable channels ('keep', '1', '2'), target LUFS, and true-peak ceiling.

Dependencies: Python 3.10+, ffmpeg/ffprobe (PATH, --ffmpeg-dir, or local @remotion/compositor-*).
"""

from __future__ import annotations

import argparse
import array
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


def ffmpeg_has_filter(ffmpeg: str, filter_name: str) -> bool:
    res = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True)
    if res.returncode != 0:
        return False
    # Match exact FFmpeg filter-table format: " T.. rubberband  A->A  ..." (avoids matching description text)
    pattern = re.compile(rf"^\s*[A-Z\.]{{3,}}\s+{re.escape(filter_name)}\s")
    return any(pattern.search(line) for line in res.stdout.splitlines())


def decode_for_inspection(ffmpeg: str, src: Path, inspect_sr: int = 16000) -> tuple[list[int], int]:
    """Decode any audio file safely to mono 16-bit PCM in temp for silence & validity checks."""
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


def cap_internal_pauses_wav(
    ffmpeg: str,
    src: Path,
    dst_wav: Path,
    ss: float,
    to_t: float,
    sr: int,
    channels: int,
    silence_db: float,
    max_pause_s: float,
) -> dict[str, Any]:
    """Cap internal silence gaps longer than max_pause_s with breath-safety padding and 14ms crossfades (stdlib only)."""
    with tempfile.TemporaryDirectory() as tmp:
        raw_wav = Path(tmp) / "seg.wav"
        res = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-v", "error", "-ss", f"{ss:.4f}", "-to", f"{to_t:.4f}", "-i", str(src),
             "-vn", "-ar", str(sr), "-ac", str(channels), "-c:a", "pcm_s16le", str(raw_wav)],
            capture_output=True, text=True,
        )
        if res.returncode != 0 or not raw_wav.exists():
            raise RuntimeError(f"Failed to decode clip for pause capping: {res.stderr.strip()}")
        with wave.open(str(raw_wav), "rb") as w:
            n_frames = w.getnframes()
            ch = w.getnchannels()
            raw = w.readframes(n_frames)

    interleaved = array.array("h")
    interleaved.frombytes(raw)
    if sys.byteorder != "little":
        interleaved.byteswap()
    # Build mono envelope per 10ms hop
    hop = max(1, int(sr * 0.010))
    win = max(1, int(sr * 0.020))
    n_hops = max(1, (n_frames - win) // hop + 1)
    thr = 10 ** (silence_db / 20.0)

    speech: list[bool] = []
    for h_idx in range(n_hops):
        f0 = h_idx * hop
        f1 = min(n_frames, f0 + win)
        sq = 0.0
        cnt = 0
        for f in range(f0, f1):
            base = f * ch
            m = sum(interleaved[base + c] for c in range(ch)) / ch
            sq += m * m
            cnt += 1
        rms = math.sqrt(sq / max(1, cnt)) / 32768.0
        speech.append(rms > thr)

    # Expand active speech mask by 30ms (3 hops) on each side to preserve breaths and plosives
    padded = list(speech)
    pad_hops = 3
    for i, active in enumerate(speech):
        if active:
            for k in range(max(0, i - pad_hops), min(n_hops, i + pad_hops + 1)):
                padded[k] = True

    max_sil_hops = max(1, int(round(max_pause_s / 0.010)))
    xfade_frames = max(8, int(sr * 0.014))
    segments: list[array.array] = []
    pauses_capped = 0

    i = 0
    while i < n_hops:
        j = i
        st = padded[i]
        while j < n_hops and padded[j] == st:
            j += 1
        f0 = i * hop
        f1 = n_frames if j >= n_hops else min(n_frames, j * hop)
        span_frames = f1 - f0
        keep_frames = max(xfade_frames * 2, int(round(max_pause_s * sr)))
        if st or (j - i) <= max_sil_hops or span_frames <= keep_frames:
            segments.append(interleaved[f0 * ch:f1 * ch])
        else:
            left_f = keep_frames // 2
            right_f = keep_frames - left_f
            # Emit left and right slices separately so the crossfade loop blends the midpoint seam smoothly (zero click)
            segments.append(interleaved[f0 * ch:(f0 + left_f) * ch])
            segments.append(interleaved[(f1 - right_f) * ch:f1 * ch])
            pauses_capped += 1
        i = j

    if not segments:
        out_samples = array.array("h", interleaved)
    else:
        out_samples = array.array("h", segments[0])
        for nxt in segments[1:]:
            out_frames = len(out_samples) // ch
            nxt_frames = len(nxt) // ch
            n_xf = min(xfade_frames, out_frames // 3, nxt_frames // 3)
            if n_xf > 4:
                tail_start = (out_frames - n_xf) * ch
                for f in range(n_xf):
                    w = f / max(1, n_xf - 1)
                    for c in range(ch):
                        a_val = out_samples[tail_start + f * ch + c]
                        b_val = nxt[f * ch + c]
                        blended = int(round(a_val * (1.0 - w) + b_val * w))
                        out_samples[tail_start + f * ch + c] = max(-32768, min(32767, blended))
                out_samples.extend(nxt[n_xf * ch:])
            else:
                out_samples.extend(nxt)

    write_arr = array.array("h", out_samples)
    if sys.byteorder != "little":
        write_arr.byteswap()
    with wave.open(str(dst_wav), "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(write_arr.tobytes())

    return {
        "pauses_capped": pauses_capped,
        "before_s": round(n_frames / sr, 3),
        "after_s": round((len(out_samples) // ch) / sr, 3),
    }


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


def measure_loudnorm(
    ffmpeg: str,
    src: Path,
    ss: float | None,
    to_t: float | None,
    target_i: float,
    target_tp: float,
    pre_filter: str | None = None,
) -> dict[str, Any]:
    cmd = [ffmpeg, "-hide_banner"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.4f}"]
    if to_t is not None:
        cmd += ["-to", f"{to_t:.4f}"]
    af = f"loudnorm=I={target_i}:TP={target_tp}:LRA=11:print_format=json"
    if pre_filter:
        af = f"{pre_filter},{af}"
    cmd += ["-i", str(src), "-af", af, "-f", "null", "-"]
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
    parser = argparse.ArgumentParser(description="Non-destructive VO trim, optional pause-cap/tempo, and two-pass loudness normalizer.")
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
    parser.add_argument("--max-internal-pause", type=float, default=None, help="Optional max internal silence ceiling in seconds (e.g. 0.28); breath-safe pure Python PCM")
    parser.add_argument("--tempo", type=float, default=None, help="Optional formant-preserving librubberband tempo multiplier in [0.85, 1.25] (requires full FFmpeg)")
    parser.add_argument("--lufs-tolerance", type=float, default=1.5, help="Allowed |achieved_lufs - target| tolerance in LU (default 1.5)")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting pre-existing output files (not input files)")
    parser.add_argument("--allow-silent", action="store_true", help="Skip silent inputs with structured warning instead of failing")
    args = parser.parse_args()

    for label, v in [("target-lufs", args.target_lufs), ("target-tp", args.target_tp), ("silence-db", args.silence_db), ("pad-head", args.pad_head), ("pad-tail", args.pad_tail)]:
        if not math.isfinite(v):
            return fail("INVALID_ARGUMENT", f"--{label} must be finite, got {v}")
    if args.max_internal_pause is not None and (not math.isfinite(args.max_internal_pause) or args.max_internal_pause < 0.08):
        return fail("INVALID_ARGUMENT", f"--max-internal-pause must be finite and >= 0.08s, got {args.max_internal_pause}")
    if args.tempo is not None and (not math.isfinite(args.tempo) or args.tempo < 0.85 or args.tempo > 1.25):
        return fail(
            "INVALID_ARGUMENT",
            f"--tempo must stay within safe natural bounds [0.85, 1.25], got {args.tempo}. Tighten the script instead of exceeding 1.25x.",
        )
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

    pre_filter: str | None = None
    if args.tempo is not None and abs(args.tempo - 1.0) > 1e-4:
        if not ffmpeg_has_filter(ffmpeg, "rubberband"):
            return fail(
                "MISSING_FILTER",
                "FFmpeg binary lacks 'rubberband' filter required for formant-preserving --tempo adjustment. "
                "Provide a portable full FFmpeg build via --ffmpeg-dir.",
                {"ffmpeg": ffmpeg},
            )
        pre_filter = f"rubberband=tempo={args.tempo:.4f}:pitch=1.0:formant=preserved:transients=crisp:pitchq=quality:window=standard"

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

        out_ch_int = meta["channels"] if args.channels == "keep" else int(args.channels)
        out_ch = str(out_ch_int)
        ss = max(0.0, first - args.pad_head) if first > 0.06 else 0.0
        to_t = min(raw_dur, last + args.pad_tail)

        pause_info: dict[str, Any] | None = None
        try:
            with tempfile.TemporaryDirectory() as work_tmp:
                work_src = src
                work_ss: float | None = ss
                work_to: float | None = to_t

                if args.max_internal_pause is not None:
                    capped_wav = Path(work_tmp) / "capped.wav"
                    pause_info = cap_internal_pauses_wav(
                        ffmpeg, src, capped_wav, ss, to_t, args.sample_rate, out_ch_int, args.silence_db, args.max_internal_pause
                    )
                    work_src = capped_wav
                    work_ss = None
                    work_to = None

                pass1 = measure_loudnorm(ffmpeg, work_src, work_ss, work_to, args.target_lufs, args.target_tp, pre_filter=pre_filter)
                ln_flt = (
                    f"loudnorm=I={args.target_lufs}:TP={args.target_tp}:LRA=11:linear=true:"
                    f"measured_I={pass1['input_i']}:measured_TP={pass1['input_tp']}:"
                    f"measured_LRA={pass1['input_lra']}:measured_thresh={pass1['input_thresh']}:"
                    f"offset={pass1['target_offset']}:print_format=json"
                )
                full_flt = f"{pre_filter},{ln_flt}" if pre_filter else ln_flt

                fd, tmp_name = tempfile.mkstemp(prefix=".norm_", suffix=".wav", dir=str(args.output_dir))
                os.close(fd)
                tmp_path = Path(tmp_name)
                try:
                    cmd = [ffmpeg, "-y", "-hide_banner"]
                    if work_ss is not None:
                        cmd += ["-ss", f"{work_ss:.4f}"]
                    if work_to is not None:
                        cmd += ["-to", f"{work_to:.4f}"]
                    cmd += ["-i", str(work_src), "-af", full_flt, "-ar", str(args.sample_rate), "-ac", out_ch, "-c:a", "pcm_s16le", str(tmp_path)]
                    p2 = subprocess.run(cmd, capture_output=True, text=True)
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

        item: dict[str, Any] = {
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
        }
        if pause_info is not None:
            item["pause_capping"] = pause_info
        timing_changed = (args.tempo is not None and abs(args.tempo - 1.0) > 1e-4) or (
            pause_info is not None and pause_info.get("pauses_capped", 0) > 0
        )
        if args.tempo is not None:
            item["tempo"] = args.tempo
        if timing_changed:
            item["pacing_note"] = "Timing changed: rebuild captions from the newly timed masters and verify verbatim dialogue via ASR + direct listening."
        results.append(item)

    print(json.dumps({"ok": True, "processed": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
