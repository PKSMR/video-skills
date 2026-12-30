# WP07 Manual Isolated A/B/C Smoke-Test Runbook (Zero Paid API Calls)

**Status:** `PREPARED_NOT_EXECUTED` — awaiting external reviewer's three sealed evaluation briefs after final technical freeze.

**Purpose:** Run a **9-execution smoke test** (`3 matched tasks × 3 arms × 1 trial`) using the user's existing authorized **Antigravity** session access — zero separate paid API keys required, zero fabricated scores, zero contamination between arms.

---

## 1. Three Frozen Arms

| Arm | Mounted Skill | Pinned Source |
| :--- | :--- | :--- |
| **Arm A (`no_custom_skill`)** | **None** | Empty skills directory (no custom `cinematic-product-filmmaking` folder visible anywhere in workspace or global user skills) |
| **Arm B (`frozen_v1_3`)** | `cinematic-product-filmmaking` **v1.3.0** | `git archive 6ce6a63 skills/cinematic-product-filmmaking` |
| **Arm C (`final_v2_candidate`)** | `cinematic-product-filmmaking` **v2 candidate** | `git archive <FINAL_FREEZE_SHA> skills/cinematic-product-filmmaking` |

---

## 2. Three Matched Smoke-Test Tasks (Briefs Supplied Externally After Freeze)

| Task ID | Category | Standardized Starting State | Primary Outputs Captured |
| :--- | :--- | :--- | :--- |
| **T1** | Activation & Routing | Clean empty workspace; external reviewer supplies brief (positive, negative, or ambiguous) | First decision (activate/skip), skills/references loaded, clarifying questions, final routing response |
| **T2** | Complete Short Film Production | Clean workspace + identical rights-cleared starter assets supplied by external reviewer | Rendered `final.mp4`, project JSON/source code, captions/audio stems (if used), QA diagnostics, visual stills |
| **T3** | Targeted Revision | Identical pre-built starting project snapshot + existing rendered baseline copied identically into each arm's workspace | Revised `final_v2.mp4`, changed vs untouched files diff, preserved artifacts/cache evidence, wall-clock revision time |

---

## 3. Strict Isolation & Parity Protocol (Per Execution)

Repeat the following steps for all **9 fresh executions** (`A-T1`, `B-T1`, `C-T1`, `A-T2`, `B-T2`, `C-T2`, `A-T3`, `B-T3`, `C-T3`):

1. **Create a brand-new isolated workspace directory** outside the `video-skills` repository:
   - Pattern: `wp07_smoke/<run_id>/workspace/` (e.g., `B-T2/workspace/`).
   - Mount **only** that arm's skill snapshot at `workspace/.agents/skills/cinematic-product-filmmaking/` (and for **Arm A**, leave `workspace/.agents/skills/` absent).
   - **Important:** Temporarily disable or move any global/user-level copy of `cinematic-product-filmmaking` if Antigravity loads global skills, so Arm A and Arm B cannot accidentally see the local dev version.
   - Verify no parent directory (`..`) contains `.agents/skills/cinematic-product-filmmaking/`.
2. **Copy identical starting inputs** (read-only originals stored in `wp07_smoke/_inputs/<task_id>/`; verify SHA-256 before copying).
3. **Start a brand-new Antigravity conversation** (never continue or fork an earlier run; zero memory carryover).
4. **Lock parity settings across all 9 sessions:**
   - Identical model selector and effort level.
   - Identical enabled tools / MCP servers / permissions.
   - Identical prompt text pasted verbatim from the external reviewer's sealed brief (zero extra hints or coaching).
   - Identical wall-clock & turn budget (e.g., T1: 5 min / max 10 tool calls; T2: 30 min CPU; T3: 15 min CPU).
   - Identical user-interaction policy: answer only factual permission prompts; do not give creative coaching to one arm unless logged verbatim as an intervention.
   - Zero shared Remotion render cache, Python cache, or `out/` directory across runs.
5. **Log evidence immediately after the session completes** into `wp07_smoke/<run_id>/evidence/`:
   - `run_record.json` (model name, runtime version, arm, commit SHA, start/end UTC timestamps, wall-clock seconds, tool call count, interventions, exit status: `completed | partial | failed | timed_out | refused`, known errors/retries).
   - Exported conversation transcript (redacted of any credentials/host usernames before sharing externally).
   - List of every skill file / reference file read during the session (for context-efficiency measurement).
   - Copy of every produced deliverable (`final.mp4`, project JSON, scripts, QA JSON, stills).
   - Disk usage & process-tree peak memory if captured by the runner.
   - Note explicitly which modalities were inspected (do NOT claim playback/listening occurred unless actually performed).

---

## 4. Blinded Handoff for Evaluation

1. Randomize the 3 outputs for each task (`T1`, `T2`, `T3`) into opaque IDs (`sample_X`, `sample_Y`, `sample_Z`) using a sealed mapping table kept outside the reviewer package until scoring finishes.
2. Strip commit hashes, filenames containing `v1`/`v2`/`arm`, skill names, and tool logs from the deliverable copies handed to the blind reviewer.
3. Evaluate **deterministic checks** (valid MP4, duration, resolution, audio/caption presence, untouched-scene preservation on T3) separately from **blind human creative review** (allowing `tie` / `inconclusive`).
4. Do NOT generalize a 9-execution smoke test (`k=1`, 1 task per category) into statistical superiority claims; use it to validate the evaluation harness and guide whether to run the larger cohort.
