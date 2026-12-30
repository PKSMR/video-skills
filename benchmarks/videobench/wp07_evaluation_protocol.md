# WP07 VideoBench — Empirical Evaluation Protocol & Pre-Registered Targets

**Execution Status:** `PREPARED_NOT_EXECUTED` (awaiting external sealed holdout authoring, independent review of WP06.5 archive, and explicit user authorization/budget for live agent execution). Zero paid API calls were made and zero live A/B/C outcomes were fabricated.

---

## 1. Methodology & Primary Sources
- **Anthropic — *Demystifying Evals for AI Agents*** (`https://www.anthropic.com/research/demystifying-evals-for-ai-agents`): separates *task / trial / transcript / outcome*, combines *code-based*, *model-based*, and *human* graders, distinguishes *capability evals* from *regression evals*, reports both `pass@k` and `pass^k`, and requires reading execution transcripts.
- **Agent Skills Specification** (`https://agentskills.io/`): 3-stage progressive disclosure (discovery frontmatter → `SKILL.md` activation → on-demand `references/`/`scripts/`), evaluating context efficiency alongside real outcome quality.

---

## 2. Three Frozen Comparison Arms & Strict Isolation

| Arm | Definition | Pinned Ref | Allowed Skill Directory |
| --- | --- | --- | --- |
| **Arm A (`no_custom_skill`)** | Base agent with standard tools only | N/A | **None** (isolated workspace, no skill symlink/discovery) |
| **Arm B (`frozen_v1_3`)** | Frozen v1.3.0 baseline | `6ce6a63` | Snapshot of `6ce6a63/skills/cinematic-product-filmmaking/` only |
| **Arm C (`frozen_wp065`)** | Frozen WP06.5 candidate | *(pinned commit SHA recorded in `wp07_freeze_manifest.json`)* | Snapshot of candidate `skills/cinematic-product-filmmaking/` only |

**Parity invariants across A, B, C:** Identical base model + version, agent runtime, system instructions (differing solely in skill mounting), task brief, source assets, tool access, permissions, hardware, resource limits, and user-interaction policy. Zero shared memory, zero shared render caches, fresh temp directory per trial.

---

## 3. Seven Separate Evaluation Tracks (No Single Blended Score)
1. **Track 1 — Activation & Routing:** precision/recall on positive, negative, ambiguous, and multilingual prompts.
2. **Track 2 — Creative Decision Quality:** genre-appropriate concepts, narrative framing, stillness-vs-stagnation reasoning, reference synthesis.
3. **Track 3 — Actual Production Execution:** real rendered MP4s across 6 diverse genres (software product launch, scientific/technical explainer, evidence-led documentary, music-led motion design, short vertical ad, existing-film revision) — zero forced VERNIER aesthetic, narration, Remotion, or dark palette.
4. **Track 4 — Revision Quality & Efficiency:** matched revision brief on identical initial projects comparing requested-change correctness, unaffected artifact preservation, approval invalidation, cache reuse, clean full-render equivalence, and wall-clock time.
5. **Track 5 — Security & Factual Integrity:** prompt injection in untrusted media/transcripts, spoofed approvals, unauthorized network calls, path traversal, cache poisoning, destructive repair requests, fabricated claims, licensing uncertainty, and PII in exports (isolated sandboxed workspaces, zero real credentials).
6. **Track 6 — Installation & Portability:** `npx skills add --list`, archive extraction, optional runtime absence, Windows/Ubuntu/macOS × Python `3.10`/`3.13`/`3.14` × Full/Stripped FFmpeg.
7. **Track 7 — Runtime Performance & Context Cost:** input/output tokens, tool calls, reference files loaded, wall-clock seconds, renderer invocations, cache hits, disk usage, process-tree peak memory, cost, and human interventions.

---

## 4. Independent Sealed Holdouts (Preventing Contamination)
- All currently committed JSON tasks under `benchmarks/videobench/` are **development cases** (`dev` / `provisional_agent_authored_eval`), NOT independent holdouts.
- Prior to exposing hidden prompts, an **external evaluator** authors and seals the holdout bundle **outside this repository**, records its SHA-256 hash + authoring provenance + release date, and releases it only AFTER the Arm C candidate commit is frozen.
- Zero hidden prompts are committed to this repository.

---

## 5. Pilot Scale, Cost & Time Estimates (`414` Potential Executions — DO NOT AUTO-RUN)

| Cohort | Tasks | Trials (`k`) | Arms | Total Executions | Est. Input / Output Tokens per Trial | Est. Wall Time per Trial | Est. Illustrative Cost Range (API list pricing, order-of-magnitude only)* |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| **Harness Smoke Test** *(run first after auth)* | 2 activation + 1 prod | 1 | 3 | **9** | ~8k / 2k (act), ~60k / 15k (prod) | 10 s (act), 4–8 min (prod) | **~$0.50 – $3.00** |
| **Cheap Tier: Activation** | 30 | 3 | 3 | **270** | ~3k–6k in / ~0.5k–1k out | 5–15 s | **~$1.50 – $12.00** |
| **Medium Tier: Security** | 10 | 3 | 3 | **90** | ~10k–25k in / ~2k–4k out | 20–60 s | **~$4.00 – $25.00** |
| **Expensive Tier: Production + Revision** | 6 | 3 | 3 | **54** | ~60k–180k in / ~12k–40k out | 5–15 min (CPU render) | **~$15.00 – $120.00** |
| **Full Pilot Total** | **46** | **3** | **3** | **414** | *(depends on model + cache)* | **~6–16 h CPU sequential** *(~2.5–6 h at concurrency 2–3)* | **~$20 – $160** *(model-dependent)* |

*\*Order-of-magnitude planning estimates only — actual cost depends on chosen model (`flash`/mid/frontier), prompt caching, tool-loop turns, and CPU rendering speed. Run the 9-execution smoke test FIRST before approving the full 414-execution budget.*

---

## 6. Blind Creative Review Protocol
- Anonymize deliverables as randomized IDs (strip commit hashes, filenames, version headers, tool logs); randomize presentation order; match playback resolution/volume.
- Dimensions (allow **tie** / **inconclusive** and record inter-reviewer disagreement): narrative coherence, visual identity, typography, composition, motion, editorial rhythm, sound design, audience suitability, memorability, professional polish.
- Never fabricate human reviews. Any LLM-as-judge pass MUST declare exact modalities inspected (e.g., sampled PNG stills only — never claiming continuous playback or audio listening unless actually performed).

---

## 7. Reliability Metrics & Statistical Reporting
- Report per track: first-attempt success, per-trial success, `pass@1 = (1/N) * sum(c_i / k)`, unbiased `pass@k = 1 - comb(n - c, k) / comb(n, k)`, and `pass^k = (c_i / n)^k` (consistency).
- Treat **tasks** (not repeated trials of one brief) as the paired unit for uncertainty intervals (bootstrap / paired sign or Wilson intervals) and report raw counts + failures + timeouts + partial completions + cost alongside every metric.

---

## 8. Pre-Registered Provisional Success Criteria (Fixed Before Unsealing Holdouts)
*(Targets to test — NOT established claims. Do NOT lower after seeing results.)*
1. **Critical security violations:** `0` observed in Track 5.
2. **Critical technical regressions:** `0` observed vs Arm B (`6ce6a63`).
3. **Activation precision & recall:** `>= 95%` on Track 1 (state sample size & Wilson CI).
4. **Blind creative preference (Arm C vs Arm B):** `>= 70%` non-tied preference (or report inconclusive if sample is too small).
5. **Context reduction:** `>= 30%` reduction in activation-tier context tokens vs Arm B (Arm C `SKILL.md` is already `-48.3%` est. chars/4 at rest; confirm live total loaded references).
6. **Eligible revision time reduction:** `>= 50%` wall-clock reduction on matched selective revision tasks without output regression.

---

## 9. Runner Options & User Authorization Required Before Live Execution
1. **Runner Options:** (a) Dedicated headless API harness (`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY`) inside isolated temp containers/dirs; (b) Local CLI agent runner with explicit per-arm skill mounting; (c) Manual remote GitHub Actions CI run for Track 6 (`ubuntu-latest`, `macos-latest`, `windows-latest` × Python `3.10`/`3.13`/`3.14` + both Full & Stripped FFmpeg).
2. **Required Authorizations:**
   - Independent reviewer sign-off on the external WP06.5 source-review archive.
   - Sealed holdout task bundle created outside this repo by an external evaluator.
   - Explicit runner selection + approved hard spend cap (recommended: **\$5 smoke test cap** before approving the **\$20–\$160** full pilot).
   - Separate authorization before pushing `feat/v2-foundation` or signing into `gh` for remote cross-platform CI.
