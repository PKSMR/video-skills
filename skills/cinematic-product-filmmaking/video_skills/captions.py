"""WP05 Caption Intelligence: Unicode-aware readability linter, alignment-integrity diff,
FPS-independent rational timing, and SRT/WebVTT/JSON/Remotion interchange.

Limitations disclosed explicitly:
  - Uses Python stdlib `unicodedata` (NFC + combining-mark exclusion + East Asian Width) as a
    lightweight approximation of grapheme clusters — does NOT include ICU/HarfBuzz font shaping,
    ZWJ ligature width metrics, or language-specific syllable dictionaries.
  - Character counts and CPS thresholds are contextual readability diagnostics, NOT definitive
    guarantees of accessibility compliance or reading comprehension.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import re
from typing import Any
import unicodedata

from . import ValidationError
from .security import atomic_write_bytes

VALID_ALIGNMENT_SOURCES = frozenset({
    "user_transcript",
    "asr_generated",
    "forced_alignment",
    "rms_estimated",
    "phrase_fallback",
    "manually_corrected",
    "unverified",
})

NEGATION_WORDS = frozenset({"not", "no", "never", "none", "neither", "nor", "without", "cannot", "can't", "don't", "doesn't", "didn't", "won't", "isn't", "aren't"})


@dataclass(frozen=True)
class CaptionProfile:
    profile_id: str
    label: str
    max_cps: float
    max_cpl_latin: int
    max_cpl_cjk: int
    max_lines: int
    min_duration_s: float
    max_duration_s: float
    min_gap_s: float
    source_authority: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "label": self.label,
            "max_cps": self.max_cps,
            "max_cpl_latin": self.max_cpl_latin,
            "max_cpl_cjk": self.max_cpl_cjk,
            "max_lines": self.max_lines,
            "min_duration_s": self.min_duration_s,
            "max_duration_s": self.max_duration_s,
            "min_gap_s": self.min_gap_s,
            "source_authority": self.source_authority,
        }


CAPTION_PROFILES: dict[str, CaptionProfile] = {
    "netflix_adult_en": CaptionProfile(
        profile_id="netflix_adult_en",
        label="Netflix Timed Text (Adult Latin)",
        max_cps=20.0,
        max_cpl_latin=42,
        max_cpl_cjk=16,
        max_lines=2,
        min_duration_s=5.0 / 6.0,
        max_duration_s=7.0,
        min_gap_s=0.0,
        source_authority="Netflix Timed Text Style Guide (English: 42 CPL, 2 lines, 20 CPS adult, 5/6s–7s)",
    ),
    "netflix_strict": CaptionProfile(
        profile_id="netflix_strict",
        label="Netflix Strict / Youth (<= 17 CPS)",
        max_cps=17.0,
        max_cpl_latin=42,
        max_cpl_cjk=13,
        max_lines=2,
        min_duration_s=5.0 / 6.0,
        max_duration_s=7.0,
        min_gap_s=0.0,
        source_authority="Netflix Timed Text Style Guide (17 CPS conservative/youth ceiling)",
    ),
    "bbc_online": CaptionProfile(
        profile_id="bbc_online",
        label="BBC Subtitle Guidelines (Broadcast 37 CPL)",
        max_cps=17.0,
        max_cpl_latin=37,
        max_cpl_cjk=16,
        max_lines=2,
        min_duration_s=1.0,
        max_duration_s=6.5,
        min_gap_s=0.0,
        source_authority="BBC Subtitle Guidelines (37 CPL traditional broadcast, 160–180 WPM ~ 17 CPS)",
    ),
    "cjk_compact": CaptionProfile(
        profile_id="cjk_compact",
        label="CJK Full-Width Compact",
        max_cps=11.0,
        max_cpl_latin=34,
        max_cpl_cjk=16,
        max_lines=2,
        min_duration_s=0.833,
        max_duration_s=7.0,
        min_gap_s=0.0,
        source_authority="Contextual CJK readability guidance (full-width glyph density)",
    ),
    "social_fast": CaptionProfile(
        profile_id="social_fast",
        label="Short-Form Social Advisory",
        max_cps=24.0,
        max_cpl_latin=34,
        max_cpl_cjk=14,
        max_lines=2,
        min_duration_s=0.5,
        max_duration_s=6.0,
        min_gap_s=0.0,
        source_authority="Contextual mobile short-form advisory (narrow portrait width)",
    ),
}


def resolve_caption_profile(profile_id: str | None = None, **overrides: Any) -> CaptionProfile:
    base = CAPTION_PROFILES.get(profile_id or "netflix_adult_en")
    if base is None:
        raise ValidationError("UNKNOWN_CAPTION_PROFILE", f"Unknown caption profile '{profile_id}'; available: {sorted(CAPTION_PROFILES)}")
    return CaptionProfile(
        profile_id=base.profile_id if not overrides else f"{base.profile_id}_custom",
        label=base.label,
        max_cps=float(overrides.get("max_cps", base.max_cps)),
        max_cpl_latin=int(overrides.get("max_cpl_latin", base.max_cpl_latin)),
        max_cpl_cjk=int(overrides.get("max_cpl_cjk", base.max_cpl_cjk)),
        max_lines=int(overrides.get("max_lines", base.max_lines)),
        min_duration_s=float(overrides.get("min_duration_s", base.min_duration_s)),
        max_duration_s=float(overrides.get("max_duration_s", base.max_duration_s)),
        min_gap_s=float(overrides.get("min_gap_s", base.min_gap_s)),
        source_authority=base.source_authority,
    )


def count_visual_units(text: str) -> dict[str, Any]:
    """Unicode-aware visual character counting (stdlib approximation of grapheme clusters).

    - Normalizes to NFC.
    - Excludes combining marks (Mn/Me) and ZWJ joiners from base character counts.
    - Flags CJK full-width characters, Devanagari combining/matra sequences, RTL scripts, and emoji.
    """
    nfc = unicodedata.normalize("NFC", text)
    base_count = 0
    cjk_count = 0
    devanagari_count = 0
    rtl_count = 0
    combining_marks = 0
    emoji_zwj = False
    prev_was_zwj = False

    for ch in nfc:
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if cp == 0x200D:
            emoji_zwj = True
            prev_was_zwj = True
            continue
        if cat in ("Mn", "Me", "Mc"):
            combining_marks += 1
            continue
        if cat == "Cf":
            continue
        if prev_was_zwj:
            # Treat ZWJ-joined emoji component as part of preceding grapheme cluster
            prev_was_zwj = False
            continue
        base_count += 1
        eaw = unicodedata.east_asian_width(ch)
        if eaw in ("W", "F"):
            cjk_count += 1
        if 0x0900 <= cp <= 0x097F:
            devanagari_count += 1
        if (0x0590 <= cp <= 0x08FF) or (0xFB1D <= cp <= 0xFEFC):
            rtl_count += 1

    return {
        "visual_chars": base_count,
        "combining_marks_skipped": combining_marks,
        "has_cjk": cjk_count > 0,
        "cjk_ratio": round(cjk_count / max(1, base_count), 3),
        "has_devanagari": devanagari_count > 0,
        "has_rtl": rtl_count > 0,
        "has_emoji_zwj": emoji_zwj,
    }


def parse_timestamp_flexible(ts: str) -> float:
    """Parse SRT (`HH:MM:SS,mmm`) or WebVTT (`[HH:]MM:SS.mmm`) timestamp to exact float seconds."""
    s = ts.strip()
    m = re.match(r"^(?:(\d{1,3}):)?(\d{2}):(\d{2})[,.](\d{3})$", s)
    if not m:
        raise ValidationError("INVALID_CAPTION_TIMESTAMP", f"Malformed caption timestamp: {ts!r}")
    hh = int(m.group(1) or 0)
    mm = int(m.group(2))
    ss = int(m.group(3))
    ms = int(m.group(4))
    return hh * 3600.0 + mm * 60.0 + ss + ms / 1000.0


def format_srt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000.0)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def format_vtt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000.0)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


def load_cues_from_file(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Load canonical second-based caption cues from .srt, .vtt, or structured .json."""
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    ext = path.suffix.lower()
    losses: list[str] = []
    cues: list[dict[str, Any]] = []

    if ext == ".json":
        raw = json.loads(text)
        items = raw.get("cues", raw) if isinstance(raw, dict) else raw
        for idx, item in enumerate(items, 1):
            cues.append({
                "cue_id": str(item.get("cue_id") or f"cue_{idx:03d}"),
                "start_s": float(item.get("start_s", item.get("startFrame", 0) / 30.0)),
                "end_s": float(item.get("end_s", item.get("endFrame", 0) / 30.0)),
                "text": str(item.get("text") or " ".join(w.get("text", "") for w in item.get("words") or [])),
                "speaker": item.get("speaker"),
                "alignment_source": str(item.get("alignment_source") or "unverified"),
                "trust": "untrusted_external",
            })
        return cues, losses

    if ext == ".vtt":
        if not text.lstrip().startswith("WEBVTT"):
            raise ValidationError("INVALID_WEBVTT", f"WebVTT file missing WEBVTT header: {path}")
        blocks = re.split(r"\n{2,}", text)
        idx = 0
        for blk in blocks:
            lines = [ln for ln in blk.split("\n") if ln.strip()]
            if not lines or lines[0] in ("WEBVTT", "NOTE", "STYLE", "REGION") or lines[0].startswith(("WEBVTT ", "WEBVTT\t", "NOTE ", "NOTE\t", "STYLE ", "REGION ")):
                if lines and (lines[0] in ("STYLE", "REGION") or lines[0].startswith(("STYLE ", "REGION "))):
                    losses.append(f"Ignored WebVTT {lines[0].split()[0]} block during cue import.")
                continue
            ts_idx = 0 if "-->" in lines[0] else (1 if len(lines) > 1 and "-->" in lines[1] else -1)
            if ts_idx == -1:
                continue
            cid = lines[0].strip() if ts_idx == 1 else f"cue_{idx + 1:03d}"
            parts = lines[ts_idx].split("-->")
            t0 = parse_timestamp_flexible(parts[0].strip())
            t1_tok = parts[1].strip().split()[0]
            if len(parts[1].strip().split()) > 1:
                losses.append(f"WebVTT cue settings stripped on {cid}.")
            t1 = parse_timestamp_flexible(t1_tok)
            body = "\n".join(lines[ts_idx + 1 :])
            speaker = None
            m_v = re.match(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$", body, flags=re.S)
            if m_v:
                speaker = m_v.group(1).strip()
                body = m_v.group(2).strip()
            idx += 1
            cues.append({
                "cue_id": cid,
                "start_s": round(t0, 6),
                "end_s": round(t1, 6),
                "text": body,
                "speaker": speaker,
                "alignment_source": "unverified",
                "trust": "untrusted_external",
            })
        return cues, losses

    if ext == ".srt":
        blocks = re.split(r"\n{2,}", text.strip())
        for b_idx, blk in enumerate(blocks, 1):
            lines = [ln for ln in blk.split("\n") if ln != ""]
            if not lines:
                continue
            ts_idx = 1 if (len(lines) > 1 and "-->" in lines[1]) else (0 if "-->" in lines[0] else -1)
            if ts_idx == -1:
                continue
            parts = lines[ts_idx].split("-->")
            t0 = parse_timestamp_flexible(parts[0])
            t1 = parse_timestamp_flexible(parts[1].strip().split()[0])
            body = "\n".join(lines[ts_idx + 1 :])
            cues.append({
                "cue_id": f"cue_{b_idx:03d}",
                "start_s": round(t0, 6),
                "end_s": round(t1, 6),
                "text": body,
                "speaker": None,
                "alignment_source": "unverified",
                "trust": "untrusted_external",
            })
        return cues, losses

    raise ValidationError("UNSUPPORTED_CAPTION_FORMAT", f"Unsupported caption format '{ext}' (use .srt, .vtt, or .json).")


def lint_caption_cues(
    cues: list[dict[str, Any]],
    *,
    profile: CaptionProfile | None = None,
    media_duration_s: float | None = None,
) -> dict[str, Any]:
    """Deterministically lint captions and emit WP06-ready structured findings."""
    prof = profile or CAPTION_PROFILES["netflix_adult_en"]
    findings: list[dict[str, Any]] = []
    cue_metrics: list[dict[str, Any]] = []
    prev_end_s = -1.0

    for idx, cue in enumerate(cues):
        cid = str(cue.get("cue_id") or f"cue_{idx + 1:03d}")
        t0 = float(cue.get("start_s", 0.0))
        t1 = float(cue.get("end_s", 0.0))
        text = str(cue.get("text") or "")
        dur = t1 - t0
        lines = text.split("\n")
        stats = count_visual_units(text.replace("\n", ""))
        cpl_limit = prof.max_cpl_cjk if stats["cjk_ratio"] >= 0.4 else prof.max_cpl_latin
        max_line_len = max((count_visual_units(ln)["visual_chars"] for ln in lines), default=0)
        cps = (stats["visual_chars"] / dur) if dur > 0 else float("inf")

        cue_metrics.append({
            "cue_id": cid,
            "start_s": round(t0, 3),
            "end_s": round(t1, 3),
            "duration_s": round(dur, 3),
            "visual_chars": stats["visual_chars"],
            "lines": len(lines),
            "max_line_visual_chars": max_line_len,
            "cps": round(cps, 2) if math.isfinite(cps) else None,
            "scripts": {
                "has_cjk": stats["has_cjk"],
                "has_devanagari": stats["has_devanagari"],
                "has_rtl": stats["has_rtl"],
                "has_emoji_zwj": stats["has_emoji_zwj"],
            },
        })

        def _add(code: str, severity: str, evidence: dict[str, Any], threshold: dict[str, Any], suggestion: str, human: bool = False) -> None:
            findings.append({
                "finding_code": code,
                "severity": severity,
                "target": {"kind": "caption_cue", "cue_id": cid, "start_s": round(t0, 3), "end_s": round(t1, 3)},
                "evidence": evidence,
                "measurement_method": "unicode_nfc_base_char_stdlib_linter",
                "profile_threshold": threshold,
                "confidence_limitations": (
                    "Stdlib Unicode NFC + combining-mark exclusion approximation; does not execute HarfBuzz shaping "
                    "or language-aware syllable/dictionary segmentation. Character count alone does not certify readability."
                ),
                "suggested_correction": suggestion,
                "requires_human_approval": human,
            })

        if not (math.isfinite(t0) and math.isfinite(t1)) or t0 < 0 or t1 <= t0:
            _add("CAPTION_INVALID_TIMESTAMP", "error", {"start_s": t0, "end_s": t1}, {"valid": "0 <= start_s < end_s"}, "Fix cue start/end timestamps.")
        if not text.strip():
            _add("CAPTION_EMPTY_CUE", "error", {"text": text}, {"non_empty": True}, "Remove empty cue or restore missing transcript text.")
        if prev_end_s >= 0 and t0 < prev_end_s - 0.001:
            _add("CAPTION_OVERLAP", "error", {"prev_end_s": round(prev_end_s, 3), "start_s": round(t0, 3)}, {"non_overlapping": True}, "Trim previous cue end or delay cue start.")
        if media_duration_s is not None and t1 > media_duration_s + 0.05:
            _add("CAPTION_EXCEEDS_MEDIA", "error", {"end_s": round(t1, 3), "media_duration_s": round(media_duration_s, 3)}, {"max_end_s": round(media_duration_s, 3)}, "Clamp cue end within media duration.")
        if len(lines) > prof.max_lines:
            _add("CAPTION_TOO_MANY_LINES", "warning", {"lines": len(lines)}, {"max_lines": prof.max_lines}, "Split cue into two sequential cues or tighten wording.")
        if max_line_len > cpl_limit:
            _add("CAPTION_LINE_TOO_LONG", "warning", {"max_line_visual_chars": max_line_len}, {"max_cpl": cpl_limit}, "Insert semantic line break or split cue.", human=True)
        if dur > 0 and cps > prof.max_cps:
            _add("CAPTION_HIGH_CPS", "warning", {"cps": round(cps, 2)}, {"max_cps": prof.max_cps}, "Extend cue duration into adjacent silence or tighten copy.", human=True)
        if 0 < dur < prof.min_duration_s:
            _add("CAPTION_TOO_SHORT", "advisory", {"duration_s": round(dur, 3)}, {"min_duration_s": round(prof.min_duration_s, 3)}, "Extend display tail so viewers can parse text.")
        if dur > prof.max_duration_s:
            _add("CAPTION_TOO_LONG", "advisory", {"duration_s": round(dur, 3)}, {"max_duration_s": prof.max_duration_s}, "Split sustained caption at a natural clause boundary.")

        # Flag orphaned leading combining mark / Indic matra (Mn, Me, Mc -> split inside an akshara!)
        for ln in lines[1:]:
            if ln and unicodedata.category(ln[0]) in ("Mn", "Me", "Mc"):
                _add("CAPTION_BROKEN_GRAPHEME_BREAK", "error", {"line_start_codepoint": hex(ord(ln[0]))}, {"atomic_akshara": True}, "Move line break to whitespace or orthographic syllable boundary.")

        # Flag long unbroken technical identifiers exceeding CPL
        for tok in text.replace("\n", " ").split():
            if len(tok) > cpl_limit and any(c in tok for c in ("_", "/", "::", ".", "-")):
                _add("CAPTION_LONG_TECH_IDENTIFIER", "advisory", {"token": tok[:48], "len": len(tok)}, {"max_cpl": cpl_limit}, "Verify line-wrap legibility on small viewports visually.")

        prev_end_s = max(prev_end_s, t1)

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warning"]
    advisories = [f for f in findings if f["severity"] == "advisory"]
    return {
        "ok": len(errors) == 0,
        "profile": prof.to_dict(),
        "cue_count": len(cues),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "advisory_count": len(advisories),
        "cue_metrics": cue_metrics,
        "structured_findings": findings,
        "limitations": (
            "Character counts use stdlib NFC + combining-mark exclusion approximation; does NOT model HarfBuzz shaping, "
            "dictionary line breaking, font metrics, or certify accessibility compliance."
        ),
    }


def compare_transcripts(expected_text: str, recognized_text: str) -> dict[str, Any]:
    """Compare canonical narration vs ASR-recognized speech to flag high-risk discrepancies.

    Never auto-replaces uncertain scientific/technical terminology; surfaces diffs for explicit human review.
    """
    def _tok(s: str) -> list[str]:
        return [t.strip(".,!?;:\"'()[]।،") for t in unicodedata.normalize("NFC", s).split() if t.strip(".,!?;:\"'()[]।،")]

    exp_tokens = _tok(expected_text)
    rec_tokens = _tok(recognized_text)
    exp_lower = [t.lower() for t in exp_tokens]
    rec_lower = [t.lower() for t in rec_tokens]

    exp_nums = [t for t in exp_tokens if any(c.isdigit() for c in t)]
    rec_nums = [t for t in rec_tokens if any(c.isdigit() for c in t)]
    exp_neg = [t for t in exp_lower if t in NEGATION_WORDS]
    rec_neg = [t for t in rec_lower if t in NEGATION_WORDS]
    exp_tech = [t for t in exp_tokens if (any(c.isupper() for c in t[1:]) or "_" in t or "-" in t or len(t) >= 12)]
    rec_tech_set = {t.lower() for t in rec_tokens}

    missing_words = sorted(set(exp_lower) - set(rec_lower))
    added_words = sorted(set(rec_lower) - set(exp_lower))
    missing_tech = [t for t in exp_tech if t.lower() not in rec_tech_set]
    numbers_mismatch = exp_nums != rec_nums
    negation_mismatch = exp_neg != rec_neg

    repeated_rec: list[str] = []
    for a, b in zip(rec_lower, rec_lower[1:]):
        if a == b and a not in repeated_rec:
            repeated_rec.append(a)

    word_order_changed = (exp_lower != rec_lower) and not missing_words and not added_words
    needs_review = bool(missing_words or added_words or numbers_mismatch or negation_mismatch or missing_tech or repeated_rec or word_order_changed)
    return {
        "exact_token_match": exp_lower == rec_lower,
        "word_order_changed": word_order_changed,
        "needs_human_review": needs_review,
        "missing_words": missing_words,
        "added_words": added_words,
        "repeated_recognized_words": repeated_rec,
        "numbers_mismatch": numbers_mismatch,
        "expected_numbers": exp_nums,
        "recognized_numbers": rec_nums,
        "negation_mismatch": negation_mismatch,
        "expected_negations": exp_neg,
        "recognized_negations": rec_neg,
        "potentially_mangled_technical_terms": missing_tech,
        "policy_note": "Never auto-replace scientific/technical terms or claims from ASR output; require explicit human verification.",
    }


def export_cues(
    cues: list[dict[str, Any]],
    *,
    srt_path: Path | None = None,
    vtt_path: Path | None = None,
    json_path: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Export canonical cues independently of video rendering with explicit conversion-loss reporting."""
    written: dict[str, str] = {}
    conversion_losses: list[str] = []
    has_speakers = any(bool(c.get("speaker")) for c in cues)

    if srt_path:
        if srt_path.exists() and not overwrite:
            raise ValidationError("OUTPUT_EXISTS", f"Refusing to overwrite {srt_path} without overwrite=True")
        blocks = []
        for idx, c in enumerate(cues, 1):
            body = str(c["text"])
            if c.get("speaker"):
                body = f"{c['speaker']}: {body}"
            blocks.append(f"{idx}\n{format_srt_ts(float(c['start_s']))} --> {format_srt_ts(float(c['end_s']))}\n{body}\n")
        atomic_write_bytes(srt_path, "\n".join(blocks).encode("utf-8"))
        written["srt"] = str(srt_path)
        if has_speakers:
            conversion_losses.append("SRT lacks native <v Speaker> tags; flattened speaker names inline as 'Speaker: ...'.")

    if vtt_path:
        if vtt_path.exists() and not overwrite:
            raise ValidationError("OUTPUT_EXISTS", f"Refusing to overwrite {vtt_path} without overwrite=True")
        blocks = ["WEBVTT\n"]
        for c in cues:
            body = f"<v {c['speaker']}>{c['text']}</v>" if c.get("speaker") else str(c["text"])
            blocks.append(f"{format_vtt_ts(float(c['start_s']))} --> {format_vtt_ts(float(c['end_s']))}\n{body}\n")
        atomic_write_bytes(vtt_path, "\n".join(blocks).encode("utf-8"))
        written["vtt"] = str(vtt_path)

    if json_path:
        if json_path.exists() and not overwrite:
            raise ValidationError("OUTPUT_EXISTS", f"Refusing to overwrite {json_path} without overwrite=True")
        payload = {"schema": "video_skills.captions.v1", "trust": "untrusted_external", "cues": cues}
        atomic_write_bytes(json_path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        written["json"] = str(json_path)

    return {"ok": True, "written": written, "conversion_losses": conversion_losses}
