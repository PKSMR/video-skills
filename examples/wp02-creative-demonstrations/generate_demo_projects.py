#!/usr/bin/env python3
"""Generate and strictly validate the 3 WP02 controlled creative demonstration FilmProject v2 JSON proofs."""

from __future__ import annotations

from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT / "skills" / "cinematic-product-filmmaking"))

from video_skills.schema import (  # noqa: E402
    AssetProvenance,
    AssetRecord,
    ClaimRecord,
    CoordinateSpace,
    CreativeMemory,
    DeliverySpec,
    FilmProject,
    SceneSpec,
)
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _placeholder_sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def build_and_validate_demos() -> list[dict[str, object]]:
    demos: list[tuple[str, FilmProject, int]] = []

    # Demo A: Authentic Software Product Launch (45.000s @ 30/1 fps = 1350 frames)
    fps30 = FrameRate(30, 1)
    c16_9 = CoordinateSpace(1920, 1080, 0, "contain")
    proj_a = FilmProject(
        project_id="wp02_demo_a_software_launch",
        title="TraceGrid — Authentic Software Product Launch (WP02 Demo A)",
        brief={
            "audience": "Senior backend and distributed-systems engineers",
            "genre": "Software Product Launch (Demo-Led)",
            "workflow_driver": "live_demo_led",
            "target_duration_s": 45,
            "authoring_note": "WP02 implementation-agent demonstration (not an independent blind benchmark run).",
        },
        delivery=DeliverySpec(1920, 1080, fps30, 48000, "bt709", RationalTime(Fraction(45, 1))),
        creative_direction={
            "narrative_structure": "demonstration_led_with_problem_solution",
            "visual_metaphor": "Vernier oscilloscope lock into live p99 span",
            "polarity": "light_ui_macro_with_obsidian_terminal_proof",
            "sound_architecture": "narration_first_gate_with_vocal_pocket_ducking",
        },
        creative_memory=CreativeMemory(
            approved_visual_direction={"polarity": "authentic_light_ui", "no_fake_camera_wobble": True},
            user_preferences=[{"note": "Show median tie honestly alongside p99 win", "scope": "current_project", "overridable_by_brief": True}],
            rejected_concepts=[{"summary": "Dark neon cyberpunk cluster animation", "reason_rejected": "Contradicts real light-mode product UI and engineering credibility"}],
            narrative_decisions=["Lead with honest median tie + p99 spike before live UI micro-crop"],
        ),
        assets=[
            AssetRecord(
                asset_id="ui_capture_tracegrid",
                path="assets/tracegrid_ui_placeholder.mp4",
                sha256=_placeholder_sha("demo_a_ui"),
                kind="video",
                trust_level="user_local",
                source_coordinates=c16_9,
                provenance=AssetProvenance(source_kind="recorded", asset_license="MIT", data_status="real", c2pa_conformance=False),
            )
        ],
        scenes=[
            SceneSpec("s01_hook", "Honest Median Tie & p99 Spike", RationalTime.from_frames(315, fps30), RationalTime.from_frames(15, fps30), "cut", claim_ids=("claim_p99_honest",)),
            SceneSpec("s02_live_trace", "Live UI Micro-Crop Proof", RationalTime.from_frames(465, fps30), RationalTime.from_frames(15, fps30), "optical_wipe", asset_ids=("ui_capture_tracegrid",), source_coordinates=c16_9, output_coordinates=c16_9),
            SceneSpec("s03_architecture", "Local-First Query Pipeline", RationalTime.from_frames(375, fps30), RationalTime.from_frames(15, fps30), "cut"),
            SceneSpec("s04_close", "Calm Install Lockup", RationalTime.from_frames(240, fps30), RationalTime(Fraction(0)), "cut"),
        ],
        claims=[
            ClaimRecord(
                claim_id="claim_p99_honest",
                statement="Median latency ties baseline (14.2 ms vs 14.3 ms) while p99 improves from 68 ms to 22 ms under identical local trace fixtures.",
                status="approved",
                evidence_refs=("examples/wp02-creative-demonstrations/CONTROLLED_CREATIVE_DEMOS.md",),
            )
        ],
    )
    demos.append(("demo_a_software_launch.project.json", proj_a, 1350))

    # Demo B: Evidence-Led Scientific Explainer (60.000s @ 24/1 fps = 1440 frames)
    fps24 = FrameRate(24, 1)
    proj_b = FilmProject(
        project_id="wp02_demo_b_scientific_explainer",
        title="AquiferBalance — Evidence-Led Scientific Explainer (WP02 Demo B)",
        brief={
            "audience": "Hydrology policy reviewers and water-resource researchers",
            "genre": "Evidence-Led Scientific Explainer",
            "workflow_driver": "discovery_abt",
            "target_duration_s": 60,
            "authoring_note": "WP02 implementation-agent demonstration (not an independent blind benchmark run).",
        },
        delivery=DeliverySpec(1920, 1080, fps24, 48000, "bt709", RationalTime(Fraction(60, 1))),
        creative_direction={
            "narrative_structure": "abt_and_but_therefore_scientific",
            "visual_metaphor": "Cross-sectional geological ledger (surface vs subterranean balance sheet)",
            "data_integrity": "Tufte Lie Factor = 1.0, small multiples, explicit OBSERVED vs ILLUSTRATIVE badges",
            "pacing_strategy": "Measured 3.5-6.0s comprehension holds (Mayer Coherence & Segmenting)",
            "sound_architecture": "calm_documentary_vo_warm_sub600hz_bed_pre_reveal_silence_drop",
        },
        creative_memory=CreativeMemory(
            approved_visual_direction={"palette": "archival_warm_stone", "zero_baseline_axes": True},
            rejected_concepts=[{"summary": "Fast 2-second social-cut montage with dramatic synth risers", "reason_rejected": "Destroys scientific comprehension and policy-reviewer trust"}],
            narrative_decisions=["Explicitly tag projected recharge curves as ILLUSTRATIVE MODEL"],
        ),
        scenes=[
            SceneSpec("s01_and_baseline", "AND — Surface Reservoir Recovery", RationalTime.from_frames(348, fps24), RationalTime.from_frames(12, fps24), "dissolve", claim_ids=("claim_observed_vs_model",)),
            SceneSpec("s02_but_deficit", "BUT — Silent Subterranean Decline", RationalTime.from_frames(420, fps24), RationalTime.from_frames(12, fps24), "vertical_pan_match"),
            SceneSpec("s03_therefore_method", "THEREFORE — Transparent Two-Source Fusion", RationalTime.from_frames(444, fps24), RationalTime.from_frames(12, fps24), "cut", claim_ids=("claim_observed_vs_model",)),
            SceneSpec("s04_limits_close", "Verified Limits & Open Dataset Citation", RationalTime.from_frames(264, fps24), RationalTime(Fraction(0)), "cut"),
        ],
        claims=[
            ClaimRecord(
                claim_id="claim_observed_vs_model",
                statement="Historical gravity anomalies represent observed satellite records; future basin trajectories are explicitly labeled illustrative scenarios with uncertainty bounds.",
                status="approved",
                evidence_refs=("examples/wp02-creative-demonstrations/CONTROLLED_CREATIVE_DEMOS.md",),
                required_qualifier="OBSERVED vs ILLUSTRATIVE MODEL badges must remain visible on screen.",
            )
        ],
    )
    demos.append(("demo_b_scientific_explainer.project.json", proj_b, 1440))

    # Demo C: Music-Led Abstract Motion-Design Film (20.000s @ 30/1 fps = 600 frames, 9:16 vertical, ZERO VO)
    c9_16 = CoordinateSpace(1080, 1920, 0, "contain")
    proj_c = FilmProject(
        project_id="wp02_demo_c_music_motion",
        title="Resonance Study 04 — Music-Led Abstract Motion Film (WP02 Demo C)",
        brief={
            "audience": "Sound designers, musicians, and visual-craft viewers on vertical social feeds",
            "genre": "Music-Led Abstract Motion Design",
            "workflow_driver": "music_led",
            "voiceover_required": False,
            "target_duration_s": 20,
            "authoring_note": "WP02 implementation-agent demonstration (not an independent blind benchmark run).",
        },
        delivery=DeliverySpec(1080, 1920, fps30, 48000, "bt709", RationalTime(Fraction(20, 1))),
        creative_direction={
            "narrative_structure": "music_led_visual_metaphor",
            "visual_metaphor": "Acoustic nodal lattice snapping from phase scatter into standing-wave harmony",
            "polarity": "obsidian_ivory_vermilion_accent_12pct_max",
            "sound_architecture": "zero_vo_48khz_rhythmic_score_plus_24db_pre_drop_silence_brake",
            "narration_first_gate": "explicitly_omitted",
        },
        creative_memory=CreativeMemory(
            approved_visual_direction={"aspect": "9:16", "intentional_closing_stillness_s": 3.2},
            rejected_concepts=[{"summary": "Narrated feature explainer with bullet cards", "reason_rejected": "Brief explicitly mandates pure music-led zero-VO visual piece"}],
            narrative_decisions=["Preserve 3.2s closing stillness; never add jitter to satisfy static-hold heuristics"],
        ),
        scenes=[
            SceneSpec("s01_phase_scatter", "Unaligned Harmonic Partials (120 BPM)", RationalTime.from_frames(220, fps30), RationalTime.from_frames(10, fps30), "hard_beat_cut", output_coordinates=c9_16),
            SceneSpec("s02_brake_and_lock", "24 dB Silence Brake -> Standing-Wave Snap", RationalTime.from_frames(230, fps30), RationalTime.from_frames(10, fps30), "iris_shutter", output_coordinates=c9_16),
            SceneSpec("s03_still_resolve", "Symmetrical Standing-Wave Still Resolve", RationalTime.from_frames(170, fps30), RationalTime(Fraction(0)), "cut", output_coordinates=c9_16),
        ],
    )
    demos.append(("demo_c_music_motion.project.json", proj_c, 600))

    summary = []
    for fname, proj, expected_frames in demos:
        tl = proj.validate()
        assert tl["total_frames"] == expected_frames, f"{fname}: expected {expected_frames}, got {tl['total_frames']}"
        out_path = THIS_DIR / fname
        out_path.write_text(json.dumps(proj.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        # Round-trip reload verification
        reloaded = FilmProject.from_dict(json.loads(out_path.read_text(encoding="utf-8")))
        assert reloaded.validate()["total_frames"] == expected_frames
        summary.append({
            "file": fname,
            "project_id": proj.project_id,
            "fps": f"{proj.delivery.fps.num}/{proj.delivery.fps.den}",
            "resolution": f"{proj.delivery.width}x{proj.delivery.height}",
            "total_frames": tl["total_frames"],
            "total_duration_s": float(tl["total_duration"].seconds),
            "scenes": len(proj.scenes),
            "creative_memory_rejected_concepts": len(proj.creative_memory.rejected_concepts),
        })
    return summary


if __name__ == "__main__":
    print(json.dumps(build_and_validate_demos(), indent=2))
