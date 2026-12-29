# Screen Recording & Automated Capture Guide — `<PROJECT_NAME>`

**Strict Privacy & Hygiene Rule:** Before recording or capturing, close personal emails, DMs, desktop notifications, unrelated tabs, API keys, `.env` values, cloud account IDs, and personal paths. Populate demo fixtures strictly with documented synthetic/reserved test values (`example.com`, `Demo User`, reserved dummy test numbers such as `+1-555-0100..0199`).

## Global Capture Technical Standards

| Setting | Target | Why |
|---|---|---|
| Aspect Ratio & Resolution | Match final canvas or cleanly crop/cover via `ViewportFrame`; `1920 × 1080` at `125%–150%` UI zoom (or `device_scale_factor=2` -> `3840 × 2160` Playwright Retina stills) | Prevents black pillarboxes and keeps text razor-sharp under `200%` macro crops & `<SourceMagnifier>` zooms |
| Frame Rate | Constant `30` or `60 fps` (avoid VFR) | Frame-accurate Remotion `trimBefore` cuts |
| Cursor & Theme | Visible cursor, steady intentional movements, consistent Light/Dark app theme | Clean viewer eye tracking |
| Audio & Proxy Conditioning | Record system/mic track **only** on live voice clips (mute noisy fan/keystrokes cleanly); for silent screen-only proxies, strip dead audio (`-an`) and re-encode working proxies at `keyint=15` (`-g 15 -keyint_min 15`) | Prevents audio floor clash and enables instant frame-accurate Remotion scrubbing while preserving originals untouched |
| Chrome & Scrollbar Hygiene | Crop `14–18 px` browser scrollbar cleanly; cut before `"Download started"` toasts or desktop overlays | Eliminates raw Zoom-demo look without falsifying UI |
| Automated DOM Boxes *(Optional Playwright)* | Export `el.getBoundingClientRect()` JSON (`ui_dom_boxes.json`) alongside DPR 2 captures | Eliminates manual pixel guesswork for `TrackedAnnotation` & `SourceMagnifier` |

---

## Shot List

### Shot `rec01_<SLUG>.mp4` *(or Playwright capture `live_<SLUG>_4k.png`)*
- **Purpose:** `<WHAT_THIS_SHOT_MUST_PROVE>`
- **Pre-Roll / Settled State:** `<EXACT_APP_SCREEN_AND_WAIT_CONDITION>` (e.g., fonts ready, loading spinners hidden, verified badge visible)
- **Action Steps (Calm Pace with 1s Pause Between Steps):**
  1. Hold initial screen idle for `1.0s` (clean editor pre-roll).
  2. `<ACTION_1>` (wait for UI/API settle).
  3. `<ACTION_2>` (pause `1.5s` on final verified outcome so Remotion can hold/magnify).
- **Must Be Clearly Visible:** `<UI_REGION_OR_RESULT_STRING>`
- **Fallback / Recovery Note:** If a step stalls > 3s, keep recording calmly after finishing — `inspect_media.py` can locate exact trim points without retaking unless core behavior failed; use Playwright DPR 2 capture for missing screens (comparison views, error/refusal guardrails, 3D toggles) without modifying product code.

### Shot `rec02_<SLUG>.mp4`
- **Purpose:** `<WHAT_THIS_SHOT_MUST_PROVE>`
- **Pre-Roll / Settled State:** `<STATE>`
- **Action Steps:**
  1. `<STEP_1>`
  2. `<STEP_2>`
- **Must Be Clearly Visible:** `<UI_REGION_OR_RESULT_STRING>`
