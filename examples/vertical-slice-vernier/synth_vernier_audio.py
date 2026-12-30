#!/usr/bin/env python3
"""Generate 100% original rights-cleared 48 kHz stereo multi-movement score + tactile SFX for VERNIER (24.000 s exact)."""

from __future__ import annotations

import array
import math
from pathlib import Path
import random
import sys
import wave

SR = 48000
DURATION_S = 24.0
TOTAL_SAMPLES = int(round(SR * DURATION_S))  # 1,152,000 exact samples


def clamp16(v: float) -> int:
    # Soft saturation ceiling to prevent harsh digital clipping before loudness mastering
    v = math.tanh(v * 0.92)
    return max(-32767, min(32767, int(round(v * 31000.0))))


def synthesize_vernier_score(out_wav: Path, seed: int = 2026) -> dict[str, object]:
    rng = random.Random(seed)
    left = [0.0] * TOTAL_SAMPLES
    right = [0.0] * TOTAL_SAMPLES

    # Helper to add stereo event safely
    def add_mono(t_start: float, samples_fn, n_samps: int, pan: float = 0.0, gain: float = 1.0) -> None:
        i0 = int(round(t_start * SR))
        lg = gain * math.cos((pan + 1.0) * math.pi * 0.25)
        rg = gain * math.sin((pan + 1.0) * math.pi * 0.25)
        for k in range(n_samps):
            idx = i0 + k
            if 0 <= idx < TOTAL_SAMPLES:
                val = samples_fn(k / SR, k)
                left[idx] += val * lg
                right[idx] += val * rg

    # 1. Continuous tonal bed across 4 narrative movements (smooth crossfades, never sliced)
    for i in range(TOTAL_SAMPLES):
        t = i / SR
        # Master envelope: clean 0.15s fade-in, smooth 1.4s tail resolve to exact zero at 24.000s
        m_env = min(1.0, t / 0.15) * (max(0.0, (DURATION_S - t) / 1.4) ** 1.6 if t > DURATION_S - 1.4 else 1.0)
        sig_l = 0.0
        sig_r = 0.0

        # Movement 1 (0..6.3s): Obsidian drift tension — A2 (110Hz) + slowly detuning 110 -> 111.8Hz + E3 fifth
        if t < 6.4:
            w1 = min(1.0, t / 0.4) * (max(0.0, (6.4 - t) / 0.6) if t > 5.8 else 1.0)
            drift_hz = 110.0 + 1.8 * min(1.0, t / 5.8)
            sub = 0.26 * math.sin(2 * math.pi * 55.0 * t)
            pad_l = 0.20 * math.sin(2 * math.pi * 110.0 * t) + 0.11 * math.sin(2 * math.pi * 164.81 * t)
            pad_r = 0.20 * math.sin(2 * math.pi * drift_hz * t) + 0.11 * math.sin(2 * math.pi * (164.81 + 0.8 * (t / 6.0)) * t)
            sig_l += (sub + pad_l) * w1
            sig_r += (sub + pad_r) * w1

        # Movement 2 (5.9..14.4s): Daylight clarity — Warm D-major9 harmonic foundation (D2 73.42, A2 110, F#3 185, E4 329.63)
        if 5.8 <= t < 14.5:
            w2 = min(1.0, (t - 5.8) / 0.35) * (max(0.0, (14.5 - t) / 0.5) if t > 14.0 else 1.0)
            bass = 0.25 * math.sin(2 * math.pi * 73.42 * t) + 0.10 * math.sin(2 * math.pi * 146.83 * t)
            warm_l = 0.14 * math.sin(2 * math.pi * 220.0 * t) + 0.08 * math.sin(2 * math.pi * 277.18 * t)
            warm_r = 0.14 * math.sin(2 * math.pi * 220.0 * t + 0.4) + 0.08 * math.sin(2 * math.pi * 329.63 * t)
            sig_l += (bass + warm_l) * w2
            sig_r += (bass + warm_r) * w2

        # Movement 3 (13.9..19.9s): Selective studio lock — E-minor9/G drive (82.41, 123.47, 246.94, 293.66)
        if 13.8 <= t < 20.0:
            w3 = min(1.0, (t - 13.8) / 0.35) * (max(0.0, (20.0 - t) / 0.5) if t > 19.5 else 1.0)
            bass = 0.24 * math.sin(2 * math.pi * 82.41 * t) + 0.10 * math.sin(2 * math.pi * 164.81 * t)
            mid_l = 0.13 * math.sin(2 * math.pi * 246.94 * t) + 0.07 * math.sin(2 * math.pi * 369.99 * t)
            mid_r = 0.13 * math.sin(2 * math.pi * 293.66 * t) + 0.07 * math.sin(2 * math.pi * 329.63 * t)
            sig_l += (bass + mid_l) * w3
            sig_r += (bass + mid_r) * w3

        # Movement 4 (19.3..24.0s): Resolved precision brass open fifth — D2 + A2 + D3 + A3 + F#4
        if t >= 19.2:
            w4 = min(1.0, (t - 19.2) / 0.45)
            chord_l = (
                0.28 * math.sin(2 * math.pi * 73.42 * t)
                + 0.18 * math.sin(2 * math.pi * 146.83 * t)
                + 0.12 * math.sin(2 * math.pi * 220.0 * t)
                + 0.07 * math.sin(2 * math.pi * 369.99 * t)
            )
            chord_r = (
                0.28 * math.sin(2 * math.pi * 73.42 * t)
                + 0.18 * math.sin(2 * math.pi * 146.83 * t + 0.2)
                + 0.12 * math.sin(2 * math.pi * 220.0 * t + 0.35)
                + 0.07 * math.sin(2 * math.pi * 440.0 * t)
            )
            sig_l += chord_l * w4
            sig_r += chord_r * w4

        left[i] += sig_l * m_env
        right[i] += sig_r * m_env

    # 2. Rhythmic watchmaker ticks (Act I: 0.25s..5.5s, 120 BPM with slight micro-drift on off-beats)
    for step in range(22):
        t_tick = 0.25 + step * 0.25 + (0.012 * (step / 22.0) if step % 2 == 1 else 0.0)
        accent = 1.0 if step % 4 == 0 else 0.55
        freq = 1680.0 if step % 4 == 0 else 1240.0
        pan = -0.22 if step % 2 == 0 else 0.22
        add_mono(
            t_tick,
            lambda dt, _k, f=freq: (math.sin(2 * math.pi * f * dt) * 0.7 + math.sin(2 * math.pi * f * 2.1 * dt) * 0.3) * math.exp(-dt * 190.0),
            int(0.045 * SR),
            pan=pan,
            gain=0.18 * accent,
        )

    # 3. Crystalline rhythmic arpeggio pulses in Act II (6.0s..13.75s) & Act III (14.25s..19.0s)
    arp_notes_2 = [293.66, 369.99, 440.0, 587.33, 659.25, 587.33, 440.0, 369.99]
    for step in range(32):
        t_n = 6.0 + step * 0.25
        hz = arp_notes_2[step % len(arp_notes_2)]
        pan = -0.35 + 0.70 * ((step % 4) / 3.0)
        add_mono(
            t_n,
            lambda dt, _k, f=hz: (math.sin(2 * math.pi * f * dt) * 0.65 + math.sin(2 * math.pi * f * 2.0 * dt) * 0.22) * math.exp(-dt * 9.5) * min(1.0, dt / 0.008),
            int(0.32 * SR),
            pan=pan,
            gain=0.16,
        )

    arp_notes_3 = [329.63, 392.0, 493.88, 587.33, 659.25, 493.88]
    for step in range(20):
        t_n = 14.25 + step * 0.25
        hz = arp_notes_3[step % len(arp_notes_3)]
        pan = 0.30 if step % 2 == 0 else -0.30
        add_mono(
            t_n,
            lambda dt, _k, f=hz: (math.sin(2 * math.pi * f * dt) * 0.7 + math.sin(2 * math.pi * f * 1.5 * dt) * 0.18) * math.exp(-dt * 10.5) * min(1.0, dt / 0.008),
            int(0.28 * SR),
            pan=pan,
            gain=0.15,
        )

    # 4. Motivated optical-shutter transitions & caliper lock foley at exact transition centers (6.0s, 14.0s, 19.5s)
    for t_tr, base_hz in [(6.0, 88.0), (14.0, 98.0), (19.5, 73.42)]:
        # Pre-transition filtered breath whoosh
        lp = [0.0]
        bp = [0.0]
        n_w = int(0.45 * SR)
        noise_buf = [rng.random() * 2.0 - 1.0 for _ in range(n_w)]
        whoosh = []
        for k in range(n_w):
            norm = k / n_w
            env = math.sin(math.pi * norm) ** 1.5
            lp[0] += 0.12 * (noise_buf[k] - lp[0])
            bp[0] += 0.03 * (lp[0] - bp[0])
            whoosh.append((lp[0] - bp[0]) * env)
        add_mono(t_tr - 0.35, lambda _dt, k, wb=whoosh: wb[k], n_w, pan=0.0, gain=0.22)
        # Tactile mechanical detent impact right on transition lock
        add_mono(
            t_tr,
            lambda dt, _k, bh=base_hz: (
                math.sin(2 * math.pi * (bh + 70.0 * math.exp(-dt * 35.0)) * dt) * math.exp(-dt * 12.0) * 0.7
                + math.sin(2 * math.pi * 880.0 * dt) * math.exp(-dt * 26.0) * 0.25
            ),
            int(0.55 * SR),
            pan=0.0,
            gain=0.34,
        )

    # Write exact 1,152,000 stereo 16-bit PCM frames
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    interleaved = array.array("h")
    for i in range(TOTAL_SAMPLES):
        interleaved.append(clamp16(left[i]))
        interleaved.append(clamp16(right[i]))
    if sys.byteorder != "little":
        interleaved.byteswap()
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(interleaved.tobytes())

    return {"path": str(out_wav), "sample_rate": SR, "channels": 2, "samples": TOTAL_SAMPLES, "duration_s": DURATION_S}


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("vernier_score_raw.wav")
    print(synthesize_vernier_score(out))
