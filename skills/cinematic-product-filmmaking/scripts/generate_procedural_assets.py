#!/usr/bin/env python3
"""Deterministic procedural texture and subtle UI SFX generator using Python stdlib only.

Outputs:
  - Seamless monochrome paper/film grain RGBA PNG tile
  - Mono 16-bit PCM WAV SFX pack (key-click, card-pop, wipe-whoosh, swell-rise, brand-impact, ui-confirm)

Safety: Refuses to overwrite existing files unless --overwrite is passed; stages via atomic temp files.
Dependencies: Python 3.10+ stdlib only (no third-party packages).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import struct
import sys
import tempfile
import wave
import zlib
from pathlib import Path


def atomic_write_bytes(target: Path, data: bytes, overwrite: bool) -> None:
    if target.exists() and not overwrite:
        raise FileExistsError(f"Output exists (pass --overwrite to replace): {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".asset_", suffix=target.suffix, dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def encode_rgba_png(size: int, pixels: list[tuple[int, int, int, int]]) -> bytes:
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        row_start = y * size
        for x in range(size):
            raw.extend(pixels[row_start + x])

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def generate_grain_tile(out_path: Path, size: int = 512, seed: int = 42, overwrite: bool = False, neutral: bool = False) -> None:
    """Generate a seamless deterministic RGBA grain tile.

    Default (neutral=False) preserves legacy warm paper tint (tone, tone-2, tone-6).
    Pass neutral=True (--neutral) for strict grayscale RGB equality (tone, tone, tone).
    """
    if size < 16 or size > 4096:
        raise ValueError(f"--grain-size must be in [16, 4096], got {size}")
    rng = random.Random(seed)
    pixels: list[tuple[int, int, int, int]] = []
    for _ in range(size * size):
        tone = max(0, min(255, int(rng.gauss(128, 36))))
        alpha = rng.randint(14, 42)
        if neutral:
            pixels.append((tone, tone, tone, alpha))
        else:
            pixels.append((tone, max(0, tone - 2), max(0, tone - 6), alpha))
    atomic_write_bytes(out_path, encode_rgba_png(size, pixels), overwrite)


def write_wav_atomic(path: Path, samples: list[float], sample_rate: int, overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output exists (pass --overwrite to replace): {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".sfx_", suffix=".wav", dir=str(path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            buf = bytearray()
            for s in samples:
                clamped = max(-0.98, min(0.98, s))
                buf.extend(struct.pack("<h", int(clamped * 32767)))
            wf.writeframes(bytes(buf))
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def synth_sfx(sfx_dir: Path, sr: int = 48000, seed: int = 100, overwrite: bool = False) -> list[str]:
    if sr < 8000 or sr > 192000:
        raise ValueError(f"--sample-rate must be in [8000, 192000], got {sr}")
    files: list[str] = []

    def save(name: str, samples: list[float]) -> None:
        target = sfx_dir / name
        write_wav_atomic(target, samples, sr, overwrite)
        files.append(str(target))

    rng = random.Random(seed + 1)
    save("key-click.wav", [
        ((math.sin(2 * math.pi * 1150 * (i / sr)) * 0.45 + math.sin(2 * math.pi * 2400 * (i / sr)) * 0.25)
         + (rng.random() * 2 - 1) * 0.35 * math.exp(-(i / sr) * 320.0)) * math.exp(-(i / sr) * 170.0) * 0.55
        for i in range(int(0.040 * sr))
    ])

    rng = random.Random(seed + 2)
    pop = []
    for i in range(int(0.085 * sr)):
        t = i / sr
        freq = 320.0 + 480.0 * math.exp(-t * 95.0)
        pop.append((math.sin(2 * math.pi * freq * t) * 0.55 + (rng.random() * 2 - 1) * 0.30 * math.exp(-t * 160.0)) * math.exp(-t * 58.0) * 0.50)
    save("card-pop.wav", pop)

    rng = random.Random(seed + 3)
    wipe, lp, bp = [], 0.0, 0.0
    n_wipe = int(0.380 * sr)
    for i in range(n_wipe):
        t = i / sr
        norm = i / n_wipe
        env = math.sin(math.pi * norm) ** 1.4
        white = rng.random() * 2 - 1
        lp += 0.14 * (white - lp)
        bp += 0.04 * (lp - bp)
        wipe.append(((lp - bp) * 0.85 + math.sin(2 * math.pi * (110.0 + 70.0 * norm) * t) * 0.12) * env * 0.50)
    save("wipe-whoosh.wav", wipe)

    n_swell = int(1.30 * sr)
    save("swell-rise.wav", [
        (0.48 * math.sin(2 * math.pi * 110.0 * (i / sr))
         + 0.30 * math.sin(2 * math.pi * 165.0 * (i / sr))
         + 0.18 * math.sin(2 * math.pi * 220.0 * (i / sr)))
        * (min(1.0, (i / n_swell) / 0.35) ** 1.5) * min(1.0, (1.0 - (i / n_swell)) / 0.25) * 0.42
        for i in range(n_swell)
    ])

    imp = []
    for i in range(int(0.85 * sr)):
        t = i / sr
        thud = math.sin(2 * math.pi * (58.0 + 68.0 * math.exp(-t * 32.0)) * t) * 0.65 * math.exp(-t * 11.0)
        chime = (math.sin(2 * math.pi * 440.0 * t) * 0.25 + math.sin(2 * math.pi * 660.0 * t) * 0.15) * math.exp(-t * 5.0)
        imp.append((thud + chime) * 0.58)
    save("brand-impact.wav", imp)

    conf = []
    for i in range(int(0.240 * sr)):
        t = i / sr
        a = math.sin(2 * math.pi * 587.33 * t) * math.exp(-t * 22.0) * 0.35
        b = math.sin(2 * math.pi * 880.0 * max(0.0, t - 0.065)) * math.exp(-max(0.0, t - 0.065) * 18.0) * 0.35 if t >= 0.065 else 0.0
        conf.append(a + b)
    save("ui-confirm.wav", conf)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate procedural paper grain PNG and crisp mono WAV SFX.")
    parser.add_argument("--grain-out", type=Path, default=Path("public/assets/textures/paper-grain-512.png"))
    parser.add_argument("--grain-size", type=int, default=512)
    parser.add_argument("--sfx-dir", type=Path, default=Path("public/audio/sfx"))
    parser.add_argument("--sample-rate", type=int, default=48000, help="Output WAV sample rate Hz (default 48000 to match video pipeline)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--neutral", action="store_true", help="Emit strict neutral grayscale grain (R=G=B) instead of legacy warm tint")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting existing generated assets")
    args = parser.parse_args()

    try:
        generate_grain_tile(args.grain_out, args.grain_size, args.seed, args.overwrite, neutral=args.neutral)
        sfx_files = synth_sfx(args.sfx_dir, args.sample_rate, args.seed, args.overwrite)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1

    print(f"Generated grain tile: {args.grain_out}")
    print(f"Generated {len(sfx_files)} SFX files in: {args.sfx_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
