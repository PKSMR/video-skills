# Screen Recording Capture Guide — `<PROJECT_NAME>`

**Strict Privacy & Hygiene Rule:** Before recording, close personal emails, Slack/Teams DMs, desktop notifications, unrelated browser tabs, API keys, `.env` values, and personal paths. Populate demo fixtures strictly with documented synthetic/reserved test values (`example.com`, `Demo User`, reserved dummy test numbers such as `+1-555-0100..0199` — never guess arbitrary real phone numbers).

## Global Capture Technical Standards

| Setting | Target | Why |
|---|---|---|
| Aspect Ratio | Match final canvas or cleanly crop/cover via `ViewportFrame` | Prevents awkward black pillarboxes |
| Capture Resolution | `<SRC_WIDTH> × <SRC_HEIGHT>` (record at >= 1080p clean scaling, 125%–150% UI zoom for readability) | Crisp text inside `<SourceMagnifier>` zooms |
| Frame Rate | Constant `30` or `60 fps` (avoid variable VFR if possible) | Frame-accurate Remotion `startFrom` cuts |
| Cursor & Theme | Visible cursor, steady intentional movements, consistent Light/Dark app theme | Clean viewer eye tracking |
| Audio | Record system/mic track **only** on live voice clips; mute noisy fan/keystrokes cleanly | Prevents audio floor clash during mix |

---

## Shot List

### Shot `rec01_<SLUG>.mp4`
- **Purpose:** `<WHAT_THIS_SHOT_MUST_PROVE>`
- **Pre-Roll State:** `<EXACT_APP_SCREEN_DATA_OR_CLI_COMMAND_READY>`
- **Action Steps (Perform Calmly with 1s Pause Between Steps):**
  1. Hold initial screen idle for `1.0s` (clean editor pre-roll).
  2. `<ACTION_1>` (wait for UI settle).
  3. `<ACTION_2>` (pause `1.5s` on final verified outcome so Remotion can hold/magnify).
- **Must Be Clearly Visible:** `<UI_REGION_OR_RESULT_STRING>`
- **Fallback / Recovery Note:** If a step stalls > 3s, keep recording calmly after finishing — `inspect_media.py` can locate exact trim points without retaking unless core behavior failed.

### Shot `rec02_<SLUG>.mp4`
- **Purpose:** `<WHAT_THIS_SHOT_MUST_PROVE>`
- **Pre-Roll State:** `<STATE>`
- **Action Steps:**
  1. `<STEP_1>`
  2. `<STEP_2>`
- **Must Be Clearly Visible:** `<UI_REGION_OR_RESULT_STRING>`
