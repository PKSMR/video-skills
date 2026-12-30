#!/usr/bin/env python3
"""Hardened caption alignment, validation, optional local ASR wrapper, and SRT/VTT exporter.

Features:
  - Validates manifest coordinates cleanly (rejects negative/non-finite/reversed intervals and source-duration overruns).
  - Lazy source waveform loading: skips FFmpeg/WAV decode completely for ASR-only runs.
  - Supports timeline mapping metadata: trim_before_s, playback_rate, scene_start_frame, cumulative_overlap_frames.
  - Optional local ASR wrapper (--transcribe-tool faster-whisper|whisper-cpp; for WhisperX, pass pre-computed 'asrWords' JSON) without auto-downloading models.
  - Approximate fallback: RMS acoustic speech-envelope + Unicode/syllable-weight alignment, OR --phrase-fallback mode.
  - Guarantees whitespace normalization (zero empty tokens) and strictly non-overlapping frame boundaries.
  - Supports JSON, TypeScript (WordCaptionBar), SRT, and WebVTT exports with atomic non-destructive writes.

Dependencies: Python 3.10+, ffmpeg/ffprobe (when inspecting media/non-WAV sources or audio energy).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import unicodedata
import wave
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


def run_cmd_with_timeout(cmd: list[str], timeout_s: float | None = 600.0, binary: bool = False) -> subprocess.CompletedProcess[Any]:
    effective_timeout = None if (timeout_s is None or timeout_s == 0) else float(timeout_s)
    popen_kwargs: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": not binary}
    if not binary:
        popen_kwargs["encoding"] = "utf-8"
        popen_kwargs["errors"] = "replace"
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
    raise FileNotFoundError(f"{exe} binary not found.")


def probe_duration_s(ffprobe: str | None, src_path: Path, timeout_s: float = 600.0) -> float | None:
    if not src_path.exists():
        return None
    if src_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(src_path), "rb") as w:
                sr = w.getframerate()
                n = w.getnframes()
                return (n / sr) if sr > 0 else None
        except Exception:
            pass
    if not ffprobe:
        return None
    res = run_cmd_with_timeout(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(src_path)],
        timeout_s=timeout_s,
    )
    if res.returncode != 0:
        return None
    try:
        dur = float((json.loads(res.stdout).get("format") or {}).get("duration"))
        return dur if math.isfinite(dur) and dur > 0 else None
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def load_wav_env(path: Path, win_s: float = 0.01) -> tuple[list[float], float]:
    with wave.open(str(path), "rb") as w:
        n, sr, ch, sw = w.getnframes(), w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError(f"Expected 16-bit PCM WAV for {path}, got sampwidth={sw}")
    s = struct.unpack(f"<{n * ch}h", raw)
    if ch > 1:
        s = [sum(s[i:i + ch]) / ch for i in range(0, len(s), ch)]
    win = max(1, int(sr * win_s))
    envs = [
        math.sqrt(sum(x * x for x in s[i:i + win]) / win) / 32768.0
        for i in range(0, len(s) - win + 1, win)
    ]
    return envs, win_s


def load_source_env(ffmpeg: str, spec: dict, win_s: float = 0.01, timeout_s: float = 600.0) -> tuple[list[float], float, float]:
    """Return (rms_envelope, win_s, env_offset_s) where env_offset_s is the source timestamp of envs[0]."""
    src_path = Path(spec["path"])
    if not src_path.exists():
        raise FileNotFoundError(f"Caption audio source not found: {src_path}")
    if src_path.suffix.lower() == ".wav" and "trim_before_s" not in spec and "duration_s" not in spec:
        try:
            envs, dt = load_wav_env(src_path, win_s)
            return envs, dt, 0.0
        except ValueError:
            pass  # 24/32-bit WAV falls through safely to FFmpeg decode
    env_offset_s = float(spec.get("trim_before_s", 0.0)) if "trim_before_s" in spec else 0.0
    with tempfile.TemporaryDirectory() as tmp:
        tmp_wav = Path(tmp) / "extract.wav"
        cmd = [ffmpeg, "-y", "-hide_banner", "-v", "error"]
        if "trim_before_s" in spec:
            cmd += ["-ss", str(spec["trim_before_s"])]
        if "duration_s" in spec:
            cmd += ["-t", str(spec["duration_s"])]
        cmd += ["-i", str(src_path), "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp_wav)]
        res = run_cmd_with_timeout(cmd, timeout_s=timeout_s)
        if res.returncode != 0 or not tmp_wav.exists() or tmp_wav.stat().st_size == 0:
            raise RuntimeError(f"Failed to decode source audio {src_path}: {res.stderr.strip()}")
        envs, dt = load_wav_env(tmp_wav, win_s)
        return envs, dt, env_offset_s


def tokenize_words(text: str) -> list[str]:
    """Whitespace-safe Unicode word splitter that never produces empty tokens."""
    normalized = unicodedata.normalize("NFC", text).strip()
    return [tok for tok in re.split(r"\s+", normalized) if tok]


def unicode_word_weight(word: str) -> float:
    """Estimate relative duration weight across Latin, Devanagari/Brahmic, CJK, and RTL scripts."""
    clean = "".join(c for c in word if not unicodedata.category(c).startswith("P"))
    if not clean:
        return 1.0
    # Latin vowel-group heuristic combined with non-Latin character/syllable mass
    latin_chars = [c for c in clean.lower() if "a" <= c <= "z"]
    if len(latin_chars) >= len(clean) * 0.6:
        groups, prev_v = 0, False
        for c in latin_chars:
            v = c in "aeiouy"
            if v and not prev_v:
                groups += 1
            prev_v = v
        wt = max(1.0, float(groups))
    else:
        # Count base spacing letters (skip combining vowel signs/marks)
        base_chars = sum(1 for c in clean if not unicodedata.category(c).startswith("M"))
        wt = max(1.0, base_chars * 0.65)
    if clean.isdigit():
        wt = max(wt, len(clean) * 1.1)
    if word.endswith((",", ";", "—", "،")):
        wt += 0.5
    elif word.endswith((".", "?", "!", "”", "।")):
        wt += 0.7
    return wt


def resolve_clause_global_offset_frames(clause: dict, src_spec: dict, fps: float) -> int:
    if "global_start_frame" in clause:
        return int(clause["global_start_frame"])
    scene_start = int(clause.get("scene_start_frame", 0))
    overlap = int(clause.get("cumulative_overlap_frames", 0))
    return scene_start - overlap


def validate_clause_and_map(
    clause: dict,
    src_spec: dict,
    fps: float,
    src_duration: float | None,
) -> tuple[float, float, int]:
    trim_before = float(clause.get("trim_before_s", src_spec.get("trim_before_s", 0.0)))
    playback_rate = float(clause.get("playback_rate", src_spec.get("playback_rate", 1.0)))
    if not math.isfinite(trim_before) or trim_before < 0:
        raise ValueError(f"Invalid trim_before_s ({trim_before}) in clause '{clause.get('text', '')[:30]}'")
    if not math.isfinite(playback_rate) or playback_rate <= 0:
        raise ValueError(f"Invalid playback_rate ({playback_rate}) in clause '{clause.get('text', '')[:30]}'")

    gf = resolve_clause_global_offset_frames(clause, src_spec, fps)
    if gf < 0:
        raise ValueError(
            f"Negative global timeline frame offset rejected ({gf}); verify scene_start_frame >= cumulative_overlap_frames."
        )

    trimmed_end_limit = src_duration
    if "duration_s" in src_spec:
        spec_end = trim_before + float(src_spec["duration_s"])
        trimmed_end_limit = min(src_duration, spec_end) if src_duration is not None else spec_end

    asr_words = clause.get("asrWords")
    if asr_words is not None and len(asr_words) > 0:
        prev_end = -1.0
        for idx, item in enumerate(asr_words):
            w_txt = str(item.get("word", "")).strip()
            if not w_txt:
                raise ValueError(f"Empty word token in asrWords at index {idx}")
            ws, we = float(item["start"]), float(item["end"])
            if not (math.isfinite(ws) and math.isfinite(we)):
                raise ValueError(f"Non-finite ASR interval for '{w_txt}': [{ws}, {we}]")
            if ws < 0 or we < 0:
                raise ValueError(f"Negative ASR timestamp rejected for '{w_txt}': [{ws}, {we}]")
            if we <= ws:
                raise ValueError(f"Reversed or zero-length ASR interval rejected for '{w_txt}': [{ws}, {we}]")
            if ws < trim_before - 1e-4:
                raise ValueError(
                    f"ASR word '{w_txt}' starts at {ws:.3f}s before trimmed clip start trim_before_s={trim_before:.3f}s."
                )
            if ws < prev_end - 1e-4:
                raise ValueError(f"Overlapping ASR words rejected near '{w_txt}': {ws} < prev_end {prev_end}")
            if trimmed_end_limit is not None and we > trimmed_end_limit + 0.05:
                raise ValueError(
                    f"ASR timestamp {we:.3f}s exceeds trimmed source bound {trimmed_end_limit:.3f}s for '{w_txt}'"
                )
            prev_end = we
        return float(asr_words[0]["start"]), float(asr_words[-1]["end"]), gf

    if "t0" not in clause or "t1" not in clause:
        raise ValueError(f"Non-ASR clause missing required t0/t1 bounds: {clause.get('text', '')[:40]}")
    t0, t1 = float(clause["t0"]), float(clause["t1"])
    if not (math.isfinite(t0) and math.isfinite(t1)):
        raise ValueError(f"Non-finite clause bounds [{t0}, {t1}]")
    if t0 < 0 or t1 <= t0:
        raise ValueError(f"Invalid or reversed clause interval [{t0}, {t1}]")
    if t0 < trim_before - 1e-4:
        raise ValueError(f"Clause t0={t0:.3f}s falls before trim_before_s={trim_before:.3f}s.")
    if trimmed_end_limit is not None and t1 > trimmed_end_limit + 0.05:
        raise ValueError(f"Clause t1={t1:.3f}s exceeds trimmed source bound {trimmed_end_limit:.3f}s.")
    return t0, t1, gf


def map_source_sec_to_frame(src_sec: float, clause: dict, src_spec: dict, gf: int, fps: float) -> int:
    trim_before = float(clause.get("trim_before_s", src_spec.get("trim_before_s", 0.0)))
    playback_rate = float(clause.get("playback_rate", src_spec.get("playback_rate", 1.0)))
    clip_sec = max(0.0, (src_sec - trim_before) / playback_rate)
    return gf + int(round(clip_sec * fps))


def enforce_non_overlapping_words(out_words: list[dict], end_frame_bound: int) -> list[dict]:
    """Guarantee monotonic strictly non-overlapping frame ranges across all words in a clause."""
    if not out_words:
        return out_words
    for i, w in enumerate(out_words):
        if i > 0 and w["startFrame"] < out_words[i - 1]["endFrame"]:
            w["startFrame"] = out_words[i - 1]["endFrame"]
        min_end = w["startFrame"] + 1
        if i < len(out_words) - 1:
            max_end = max(min_end, out_words[i + 1]["startFrame"])
            w["endFrame"] = max(min_end, min(w["endFrame"], max_end))
        else:
            w["endFrame"] = max(min_end, max(w["endFrame"], end_frame_bound))
    return out_words


def parse_fps_exact(val: Any) -> float:
    """Parse numeric or rational string FPS (e.g. '30000/1001', '24000/1001', 30)."""
    from fractions import Fraction
    if isinstance(val, str) and "/" in val:
        n_s, d_s = val.split("/", 1)
        f = Fraction(int(n_s.strip()), int(d_s.strip()))
        if f <= 0:
            raise ValueError(f"Invalid fractional fps: {val!r}")
        return float(f)
    fps = float(val)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError(f"Invalid fps: {val!r}")
    return fps


def align_clause(
    envs: list[float] | None,
    dt: float,
    fps: float,
    clause: dict,
    src_spec: dict,
    src_duration: float | None,
    phrase_fallback: bool = False,
    env_offset_s: float = 0.0,
    tail_hold_s: float = 0.067,
) -> tuple[dict, str]:
    t0, t1, gf = validate_clause_and_map(clause, src_spec, fps, src_duration)
    emp_set = {e.lower() for e in clause.get("emphasis", [])}
    # F-012: FPS-independent tail hold computed in seconds -> exact frames for any FPS (24/25/30/29.97/60).
    tail_hold_frames = max(0, int(round(max(0.0, float(clause.get("tail_hold_s", tail_hold_s))) * fps)))

    asr_words = clause.get("asrWords")
    if asr_words:
        out_words = []
        for item in asr_words:
            w = unicodedata.normalize("NFC", str(item["word"]).strip())
            sf = map_source_sec_to_frame(float(item["start"]), clause, src_spec, gf, fps)
            ef = max(sf + 1, map_source_sec_to_frame(float(item["end"]), clause, src_spec, gf, fps))
            clean = w.strip('.,—!?;:"“”।،').lower()
            w_entry: dict[str, Any] = {"text": w, "startFrame": sf, "endFrame": ef, "emphasis": clean in emp_set}
            # Preserve real tool-provided confidence only — never invent confidence percentages!
            if "probability" in item and item["probability"] is not None:
                w_entry["confidence"] = round(float(item["probability"]), 4)
            elif "confidence" in item and item["confidence"] is not None:
                w_entry["confidence"] = round(float(item["confidence"]), 4)
            out_words.append(w_entry)
        enforce_non_overlapping_words(out_words, out_words[-1]["endFrame"])
        align_src = str(clause.get("alignment_source") or "asr_generated")
        return {
            "startFrame": out_words[0]["startFrame"],
            "endFrame": out_words[-1]["endFrame"] + tail_hold_frames,
            "words": out_words,
            "alignmentSource": align_src,
            **({"speaker": str(clause["speaker"])} if clause.get("speaker") else {}),
        }, "asr"

    words = tokenize_words(clause["text"])
    if not words:
        raise ValueError("Clause text contains no tokens after whitespace normalization.")

    sf_clause = map_source_sec_to_frame(t0, clause, src_spec, gf, fps)
    ef_clause = max(sf_clause + 1, map_source_sec_to_frame(t1, clause, src_spec, gf, fps))

    # Phrase-level fallback if requested or if clause duration cannot fit 1 frame per word
    if phrase_fallback or (ef_clause - sf_clause) < len(words):
        phrase_text = " ".join(words)
        return {
            "startFrame": sf_clause,
            "endFrame": ef_clause + tail_hold_frames,
            "words": [{"text": phrase_text, "startFrame": sf_clause, "endFrame": ef_clause, "emphasis": False}],
            "alignmentSource": "phrase_fallback",
            **({"speaker": str(clause["speaker"])} if clause.get("speaker") else {}),
        }, "phrase_fallback"

    assert envs is not None
    t0_rel = max(0.0, t0 - env_offset_s)
    t1_rel = max(t0_rel, t1 - env_offset_s)
    i0, i1 = max(0, int(round(t0_rel / dt))), min(len(envs), int(round(t1_rel / dt)))
    sub = envs[i0:i1] or [0.05]
    wts = [unicode_word_weight(w) for w in words]
    tot_w = sum(wts) or 1.0

    thr = 10 ** (-42 / 20)
    act = [math.sqrt(max(e, 1e-4)) if e > thr else 0.015 for e in sub]
    cum = [0.0]
    for a in act:
        cum.append(cum[-1] + a)
    tot_a = cum[-1] or 1.0

    def time_at(frac: float) -> float:
        tgt = frac * tot_a
        for idx in range(len(cum) - 1):
            if cum[idx + 1] >= tgt:
                span = (cum[idx + 1] - cum[idx]) or 1.0
                return t0 + (idx + (tgt - cum[idx]) / span) * dt
        return t1

    out_words = []
    acc = 0.0
    for w, wt in zip(words, wts):
        f0, f1 = acc / tot_w, (acc + wt) / tot_w
        acc += wt
        wt0 = 0.65 * time_at(f0) + 0.35 * (t0 + f0 * (t1 - t0))
        wt1 = 0.65 * time_at(f1) + 0.35 * (t0 + f1 * (t1 - t0))
        sf = map_source_sec_to_frame(wt0, clause, src_spec, gf, fps)
        ef = max(sf + 1, map_source_sec_to_frame(wt1, clause, src_spec, gf, fps))
        clean = w.strip('.,—!?;:"“”।،').lower()
        out_words.append({"text": w, "startFrame": sf, "endFrame": ef, "emphasis": clean in emp_set})

    enforce_non_overlapping_words(out_words, ef_clause)
    return {
        "startFrame": out_words[0]["startFrame"],
        "endFrame": out_words[-1]["endFrame"] + tail_hold_frames,
        "words": out_words,
        "alignmentSource": "rms_estimated",
        **({"speaker": str(clause["speaker"])} if clause.get("speaker") else {}),
    }, "rms_acoustic_fallback"


def format_ts_srt(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def format_ts_vtt(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


def export_subtitles(lines: list[dict], fps: float, srt_path: Path | None, vtt_path: Path | None, overwrite: bool) -> None:
    if srt_path:
        if srt_path.exists() and not overwrite:
            raise FileExistsError(f"SRT output exists without --overwrite: {srt_path}")
        blocks = []
        for idx, line in enumerate(lines, 1):
            t_start = format_ts_srt(line["startFrame"] / fps)
            t_end = format_ts_srt(line["endFrame"] / fps)
            text = " ".join(w["text"] for w in line["words"])
            blocks.append(f"{idx}\n{t_start} --> {t_end}\n{text}\n")
        atomic_write_text(srt_path, "\n".join(blocks))

    if vtt_path:
        if vtt_path.exists() and not overwrite:
            raise FileExistsError(f"WebVTT output exists without --overwrite: {vtt_path}")
        blocks = ["WEBVTT\n"]
        for line in lines:
            t_start = format_ts_vtt(line["startFrame"] / fps)
            t_end = format_ts_vtt(line["endFrame"] / fps)
            text = " ".join(w["text"] for w in line["words"])
            blocks.append(f"{t_start} --> {t_end}\n{text}\n")
        atomic_write_text(vtt_path, "\n".join(blocks))


def atomic_write_text(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".cap_", suffix=target.suffix, dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def run_local_asr_helper(
    tool: str,
    audio: Path,
    model_arg: str | None,
    asr_prompt: str | None = None,
    ffmpeg_dir: str | None = None,
    timeout_s: float = 600.0,
) -> list[dict]:
    """Optional offline ASR invocation (faster-whisper or whisper-cpp). Never auto-downloads models."""
    if tool == "faster-whisper":
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Install explicitly or supply pre-computed 'asrWords' in the manifest."
            ) from exc
        if not model_arg:
            raise ValueError("--asr-model-path is required with --transcribe-tool faster-whisper to avoid auto-downloading models.")
        model = WhisperModel(model_arg, local_files_only=True)

        # Decode via FFmpeg to 16 kHz mono float32 PCM when numpy+ffmpeg are available (avoids Windows PyAV metadata_errors bugs).
        audio_input: Any = str(audio)
        try:
            import numpy as np  # type: ignore
            ff = find_bin("ffmpeg", ffmpeg_dir)
            pcm_res = run_cmd_with_timeout(
                [ff, "-v", "error", "-i", str(audio), "-ar", "16000", "-ac", "1", "-f", "f32le", "-"],
                timeout_s=timeout_s, binary=True,
            )
            if pcm_res.returncode == 0 and pcm_res.stdout:
                audio_input = np.frombuffer(pcm_res.stdout, dtype=np.float32)
        except TimeoutError:
            raise
        except Exception:
            audio_input = str(audio)

        transcribe_kwargs: dict[str, Any] = {"word_timestamps": True}
        clean_prompt = asr_prompt.strip() if asr_prompt else ""
        if clean_prompt:
            transcribe_kwargs["initial_prompt"] = clean_prompt
        segments, _ = model.transcribe(audio_input, **transcribe_kwargs)
        words = []
        for seg in segments:
            for w in getattr(seg, "words", []) or []:
                words.append({"word": w.word.strip(), "start": round(float(w.start), 3), "end": round(float(w.end), 3)})
        return words

    if tool == "whisper-cpp":
        exe = shutil.which("whisper-cli") or shutil.which("main")
        if not exe or not model_arg:
            raise RuntimeError(
                "whisper.cpp CLI and --asr-model-path are required for local offline forced transcription."
            )
        with tempfile.TemporaryDirectory() as tmp:
            out_prefix = Path(tmp) / "out"
            cmd = [exe, "-m", model_arg, "-f", str(audio), "-ojf", "-of", str(out_prefix)]
            clean_prompt = asr_prompt.strip() if asr_prompt else ""
            if clean_prompt:
                cmd += ["--prompt", clean_prompt]
            res = run_cmd_with_timeout(cmd, timeout_s=timeout_s)
            if res.returncode != 0:
                raise RuntimeError(f"whisper.cpp failed (exit {res.returncode}): {res.stderr.strip()}")
            out_json = Path(str(out_prefix) + ".json")
            if not out_json.exists():
                raise RuntimeError("whisper.cpp exited 0 without producing expected JSON output.")
            raw = json.loads(out_json.read_text(encoding="utf-8"))
            words = []
            for item in raw.get("transcription", []):
                for tok in item.get("tokens", []):
                    t = tok.get("text", "").strip()
                    off = tok.get("offsets", {})
                    if t and off.get("to", 0) > off.get("from", 0):
                        words.append({"word": t, "start": round(off["from"] / 1000.0, 3), "end": round(off["to"] / 1000.0, 3)})
            return words

    raise ValueError(f"Unsupported --transcribe-tool: {tool}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Validated word/phrase caption aligner with ASR, fallback RMS, SRT & WebVTT export.")
    parser.add_argument("manifest", nargs="?", type=Path, help="JSON manifest describing sources and timed clauses")
    parser.add_argument("--out", type=Path, help="Optional output path (.json or .ts). Prints JSON to stdout if omitted.")
    parser.add_argument("--srt", type=Path, help="Optional SubRip (.srt) export path")
    parser.add_argument("--vtt", type=Path, help="Optional WebVTT (.vtt) export path")
    parser.add_argument("--ffmpeg-dir", help="Optional FFmpeg binary directory")
    parser.add_argument("--phrase-fallback", action="store_true", help="Emit clean whole-clause lines instead of approximate per-word estimation")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting existing --out / --srt / --vtt files")
    parser.add_argument("--tail-hold-s", type=float, default=None, help="FPS-independent cue tail hold duration in seconds (default 0.067s ~ 2f@30fps; overrides manifest tailHoldSec)")
    parser.add_argument("--ts-import-path", default="../components/WordCaptionBar", help="Configurable TypeScript import path for CaptionLine (default '../components/WordCaptionBar')")
    parser.add_argument("--transcribe-tool", choices=["faster-whisper", "whisper-cpp"], help="Optional local offline ASR helper outputting word JSON (for external WhisperX output, pass pre-computed 'asrWords' in the manifest)")
    parser.add_argument("--asr-audio", type=Path, help="Input WAV/MP4 for --transcribe-tool")
    parser.add_argument("--asr-model-path", help="Local pre-downloaded model directory/file for --transcribe-tool")
    parser.add_argument("--asr-prompt", help="Optional domain vocabulary/proper-noun hint for --transcribe-tool")
    parser.add_argument("--timeout", type=float, default=600.0, help="Per-subprocess execution deadline in seconds (default 600; 0 requires --allow-no-timeout)")
    parser.add_argument("--allow-no-timeout", action="store_true", help="Explicitly authorize disabling subprocess deadlines when --timeout 0 is set")
    args = parser.parse_args()

    if not math.isfinite(args.timeout) or args.timeout < 0:
        return fail("INVALID_ARGUMENT", f"--timeout must be finite and >= 0, got {args.timeout}")
    if args.timeout == 0 and not args.allow_no_timeout:
        return fail("INVALID_ARGUMENT", "Disabling subprocess timeouts (--timeout 0) requires explicit --allow-no-timeout.")

    if args.transcribe_tool:
        if not args.asr_audio or not args.asr_audio.exists():
            return fail("MISSING_ASR_AUDIO", "--asr-audio file is required with --transcribe-tool.")
        if args.asr_audio.stat().st_size == 0:
            return fail("EMPTY_ASR_AUDIO", f"--asr-audio file is empty (0 bytes): {args.asr_audio}")
        try:
            words = run_local_asr_helper(
                args.transcribe_tool,
                args.asr_audio,
                args.asr_model_path,
                asr_prompt=args.asr_prompt,
                ffmpeg_dir=args.ffmpeg_dir,
                timeout_s=args.timeout,
            )
            print(json.dumps({"ok": True, "asrWords": words}, indent=2, ensure_ascii=False))
            return 0
        except TimeoutError as exc:
            return fail("SUBPROCESS_TIMEOUT", str(exc))
        except Exception as exc:
            return fail("ASR_ERROR", str(exc))

    if not args.manifest or not args.manifest.exists():
        return fail("MANIFEST_NOT_FOUND", f"Manifest JSON file not found: {args.manifest}")

    try:
        data = json.loads(args.manifest.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "sources" not in data or "clauses" not in data:
            raise ValueError("Manifest JSON must be an object containing 'sources' and 'clauses'.")
        fps = parse_fps_exact(data.get("fps", 30))
        tail_hold_s = float(args.tail_hold_s if args.tail_hold_s is not None else data.get("tailHoldSec", 0.067))
        if not math.isfinite(tail_hold_s) or tail_hold_s < 0:
            raise ValueError(f"Invalid tail_hold_s: {tail_hold_s}")
    except Exception as exc:
        return fail("INVALID_MANIFEST", str(exc))

    sources: dict[str, dict] = data["sources"]
    clauses: list[dict] = data["clauses"]

    for c in clauses:
        if c.get("source") not in sources:
            return fail("UNKNOWN_SOURCE", f"Clause references undefined source '{c.get('source')}'.")

    needed_audio_sources = {c["source"] for c in clauses if not c.get("asrWords") and not args.phrase_fallback}
    ffprobe_bin = None
    ffmpeg_bin = None
    try:
        ffprobe_bin = find_bin("ffprobe", args.ffmpeg_dir)
    except FileNotFoundError:
        ffprobe_bin = None

    if needed_audio_sources:
        try:
            ffmpeg_bin = find_bin("ffmpeg", args.ffmpeg_dir)
        except FileNotFoundError as exc:
            # Only fail if at least one non-WAV source or trimmed source needs FFmpeg
            for k in needed_audio_sources:
                p = Path(sources[k]["path"])
                if p.suffix.lower() != ".wav" or "trim_before_s" in sources[k] or "duration_s" in sources[k]:
                    return fail("MISSING_FFMPEG", str(exc))

    durations: dict[str, float | None] = {}
    try:
        for k, spec in sources.items():
            durations[k] = probe_duration_s(ffprobe_bin, Path(spec["path"]), timeout_s=args.timeout)
    except TimeoutError as exc:
        return fail("SUBPROCESS_TIMEOUT", str(exc))

    envs: dict[str, tuple[list[float], float, float]] = {}
    try:
        for k in sorted(needed_audio_sources):
            spec = sources[k]
            if ffmpeg_bin:
                envs[k] = load_source_env(ffmpeg_bin, spec, timeout_s=args.timeout)
            else:
                e_vals, e_dt = load_wav_env(Path(spec["path"]))
                envs[k] = (e_vals, e_dt, 0.0)
    except TimeoutError as exc:
        return fail("SUBPROCESS_TIMEOUT", str(exc))
    except Exception as exc:
        return fail("AUDIO_LOAD_FAILED", str(exc))

    lines: list[dict] = []
    methods: list[str] = []
    try:
        for c in clauses:
            sk = c["source"]
            env_triple = envs.get(sk)
            line, method = align_clause(
                env_triple[0] if env_triple else None,
                env_triple[1] if env_triple else 0.01,
                fps, c, sources[sk], durations.get(sk),
                phrase_fallback=args.phrase_fallback,
                env_offset_s=env_triple[2] if env_triple else 0.0,
                tail_hold_s=tail_hold_s,
            )
            lines.append(line)
            methods.append(method)
    except Exception as exc:
        return fail("ALIGNMENT_VALIDATION_FAILED", str(exc))

    for i in range(len(lines) - 1):
        if lines[i + 1]["startFrame"] < lines[i]["startFrame"]:
            return fail(
                "OUT_OF_ORDER_CLAUSES",
                f"Clauses out of chronological order at index {i + 1}: "
                f"startFrame {lines[i + 1]['startFrame']} < previous {lines[i]['startFrame']}.",
            )
        # Tolerate tiny FPS-independent tail hold padding (<= 0.12s) between sequential lines, reject genuine multi-frame overlaps
        max_tol_frames = max(3, int(round(0.12 * fps)))
        if lines[i]["endFrame"] - max_tol_frames > lines[i + 1]["startFrame"]:
            return fail(
                "OVERLAPPING_CLAUSES",
                f"Clause {i} overlaps clause {i + 1}: endFrame {lines[i]['endFrame']} > next startFrame {lines[i + 1]['startFrame']}.",
            )
        if lines[i]["endFrame"] >= lines[i + 1]["startFrame"]:
            lines[i]["endFrame"] = max(lines[i]["startFrame"] + 1, lines[i + 1]["startFrame"] - 1)
            last_w = lines[i]["words"][-1]
            if last_w["endFrame"] > lines[i]["endFrame"]:
                last_w["endFrame"] = max(last_w["startFrame"] + 1, lines[i]["endFrame"])

    summary = {
        "asr": methods.count("asr"),
        "rms_acoustic_fallback": methods.count("rms_acoustic_fallback"),
        "phrase_fallback": methods.count("phrase_fallback"),
    }
    print(f"[align_captions] Done {summary} -- RMS fallback is approximate only; inspect non-ASR captions visually.", file=sys.stderr)

    payload = json.dumps(lines, indent=2, ensure_ascii=False)
    try:
        if args.out:
            if args.out.exists() and not args.overwrite:
                return fail("OUTPUT_EXISTS", f"Refusing to overwrite {args.out} without --overwrite.")
            if args.out.suffix == ".ts":
                ts = (
                    f'import type {{ CaptionLine }} from "{args.ts_import_path}";\n\n'
                    f"export const FILM_CAPTIONS: readonly CaptionLine[] = {payload};\n"
                )
                atomic_write_text(args.out, ts)
            else:
                atomic_write_text(args.out, payload)
        else:
            print(payload)

        export_subtitles(lines, fps, args.srt, args.vtt, args.overwrite)
    except FileExistsError as exc:
        return fail("OUTPUT_EXISTS", str(exc))
    except Exception as exc:
        return fail("WRITE_FAILED", str(exc))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
