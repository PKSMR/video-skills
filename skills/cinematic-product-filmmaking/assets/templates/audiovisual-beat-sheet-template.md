# Audiovisual Beat Sheet — `<PROJECT_NAME>`

Use this portable template before animating or scoring to unify **picture, camera, motion physics, voice, music, Foley, and transitions** into one cohesive plan (replaces slide-per-scene planning). Works with or without `video_skills/`.

- **Film Driver:** `narration_led | music_led | visual_led | live_demo_led | documentary_ambient | muted_first`
- **Audiovisual Production Order:** `Music-First | Narration-First | Visual-Action-First | Sound-Design-First | Integrated Iterative`
- **Energy Profile(s) & Act Progression:** e.g., `Profile 1 (Quiet & Intimate) -> Profile 3 (Curious) -> Profile 1 (Resolve)` or `Profile 8 (Experimental & Music-Driven)` *(see `references/cinematic-energy-direction.md`)*
- **Format & Exact Duration:** `<WIDTH> × <HEIGHT> @ <FPS> fps`, exact `<DURATION_S>s` (`<FRAMES>f`), audio `48 kHz` stereo

---

## 1. Shot-Level Audiovisual Beat Table

| Beat ID | Timing `[start, end)` (`s`) | Narrative Purpose & Target Feeling | Shot Scale & Perspective | Single Visual Focus & Physical Motion Behavior | Voice Intention *(or `none`)* | Musical Section & Energy (`0–10`) | Material Foley / SFX *(optional)* | Bridge to Next Beat |
|---|---:|---|---|---|---|---|---|---|
| `b01` | `[0.00, 2.20)` | `<HOOK / VISUAL QUESTION>` | `<EXTREME MACRO / WIDE>` | `<FOCAL ANCHOR + ANTICIPATION / CAMERA VELOCITY>` | `<PUNCHY HOOK or none>` | `Hook` (`6/10`) | `<MATERIAL CLICK or none>` | `<MATCH-CUT / J-CUT 0.2s>` |
| `b02` | `[2.20, 6.00)` | `<ESCALATION / PROOF>` | `<MEDIUM / CLOSE-UP>` | `<ANCHORED PUSH / LIVE ACTION / SETTLE>` | `<CLEAR CONVERSATIONAL LINE or none>` | `Development` (`7/10`) | `<WEIGHTED FOLEY>` | `<WHIP-PAN / L-CUT>` |
| `b03` | `[6.00, 7.20)` | `<CONTRAST BREATH / TURN>` | `<WIDE BREATH>` | `<INTENTIONAL STILLNESS / LIGHT SHIFT>` | `none (0.8s breath)` | `Break` (`2/10`) | `<REVERB TAIL DECAY>` | `<HARD CUT ON TRANSIENT>` |
| `b04` | `[7.20, ...)` | `<CLIMAX / PAYOFF / CLOSE>` | `<PULLBACK REVEAL>` | `<CONFIDENT CONVERGENCE + CLEAN LOCK>` | `<CLOSING TAKEAWAY or none>` | `Climax -> Resolve` (`9 -> 4/10`) | `<SUBTLE RESOLVE>` | `End hold` |

---

## 2. Optional Canonical `SceneSpec.beats` JSON Mapping (`video_skills/schema.py`)

Beats stored on `SceneSpec.beats` are **advisory planning metadata** (canonical timeline arithmetic remains exact `RationalTime` on `SceneSpec.duration` and `transition_out_overlap`):

```json
{
  "scene_id": "scene_01",
  "title": "Opening Hook",
  "duration": { "num": 6, "den": 1 },
  "energy_profile": "premium_confident",
  "beats": [
    {
      "beat_id": "b01_macro_reveal",
      "start_s": 0.0,
      "end_s": 2.2,
      "shot_scale": "extreme_macro",
      "visual_focus": "machined bezel chamfer catchlight",
      "voice_intention": "none",
      "music_section": "hook",
      "bridge": "j_cut_0.2s"
    }
  ]
}
```

---

## 3. Pre-Render Beat Sheet Gate

- [ ] Varied shot scales and beat durations (no uniform `4 s / 4 s / 4 s` slide blocks unless rhythmically intentional).
- [ ] Contrast & Hierarchy Law respected (at least one deliberate low-density breath or strip-back before the climax; not all 9 dimensions peaked at once).
- [ ] Reading-time floor respected (`~0.35–0.45 s/word` for on-screen supers + orientation time for charts/UI).
- [ ] Narrated films obey **Dialogue Foreground Law** (`+8 to +12 dB` active-speech DMR); music-led/quiet films do **not** force narration or unwanted ducking.
