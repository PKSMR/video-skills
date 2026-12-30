"""WP02 regression tests: CreativeMemory schema, progressive disclosure bounds, demos, and VideoBench creative manifest."""

from __future__ import annotations

from fractions import Fraction
import json
from pathlib import Path
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from video_skills import ValidationError  # noqa: E402
from video_skills.schema import CreativeMemory, DeliverySpec, FilmProject, SceneSpec  # noqa: E402
from video_skills.state import ProjectStore  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


class WP02CreativeIntelligenceTests(unittest.TestCase):
    def test_creative_memory_persistence_backward_compat_and_override_guard(self) -> None:
        # Reject permanent_override=True so past preferences can never override a new brief
        with self.assertRaises(ValidationError) as ctx:
            CreativeMemory(user_preferences=[{"note": "Always dark mode", "permanent_override": True}])
        self.assertEqual(ctx.exception.code, "PERMANENT_PREFERENCE_OVERRIDE_FORBIDDEN")

        # Reject rejected_concepts without summary
        with self.assertRaises(ValidationError):
            CreativeMemory(rejected_concepts=[{"summary": "   "}])

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            proj_path = ws / "film.project.json"
            fps = FrameRate(30, 1)
            proj = FilmProject(
                project_id="creative_mem_test",
                title="Creative Memory Test",
                delivery=DeliverySpec(1920, 1080, fps),
                creative_memory=CreativeMemory(
                    approved_visual_direction={"polarity": "daylight_ivory"},
                    user_preferences=[{"note": "Prefer restrained brass accent", "scope": "current_project", "overridable_by_brief": True}],
                    rejected_concepts=[{"summary": "Neon cyberpunk HUD", "reason_rejected": "Off-brand"}],
                    narrative_decisions=["Use ABT scientific spine"],
                    typography_and_color={"display": "Geometric Sans", "accent": "#D99B26"},
                    feedback_history=[{"revision": 1, "source": "user", "summary": "Center badge in Scene 2"}],
                    open_creative_questions=["Confirm closing hold duration"],
                    revision_rationale=[{"revision": 2, "target_id": "scene_02", "problem": "Off-center badge", "correction": "Center at x=510"}],
                ),
                scenes=[SceneSpec("scene_01", "Open", RationalTime.from_frames(90, fps))],
            )
            store = ProjectStore(proj_path, ws)
            store.create(proj)
            loaded = store.load()
            self.assertEqual(loaded.creative_memory.approved_visual_direction["polarity"], "daylight_ivory")
            self.assertEqual(loaded.creative_memory.rejected_concepts[0]["summary"], "Neon cyberpunk HUD")

            # Backward compatibility: v2.0 JSON omitting 'creative_memory' still loads cleanly
            raw = json.loads(proj_path.read_text(encoding="utf-8"))
            raw.pop("creative_memory", None)
            compat = FilmProject.from_dict(raw)
            self.assertEqual(compat.creative_memory.rejected_concepts, [])

    def test_skill_md_compactness_and_modular_creative_reference_structure(self) -> None:
        skill_txt = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        # Guard against re-bloat back toward v1.3's 12,300 chars (~3,065 est tokens)
        self.assertLessEqual(len(skill_txt), 7600, "SKILL.md exceeded compact progressive-disclosure budget")

        required_sections = [
            "## Purpose",
            "## Activation Conditions",
            "## Required Inputs",
            "## Decision Framework",
            "## Concrete Techniques",
            "## Counterexamples",
            "## Failure Modes",
            "## Verification Approach",
            "## Relevant Examples",
            "## Source References",
        ]
        creative_refs = [
            "workflow-routing.md",
            "reference-intelligence.md",
            "creative-direction.md",
            "cinematic-energy-direction.md",
            "cinematography-and-editing.md",
            "audio-creative-direction.md",
            "audio-and-captions.md",
            "creative-critique-and-revision.md",
        ]
        for ref in creative_refs:
            txt = (SKILL_ROOT / "references" / ref).read_text(encoding="utf-8")
            for sec in required_sections:
                self.assertIn(sec, txt, f"{ref} missing required section '{sec}'")

    def test_controlled_creative_demos_and_videobench_creative_manifest(self) -> None:
        demo_dir = REPO_ROOT / "examples" / "wp02-creative-demonstrations"
        if demo_dir.exists():
            expected_frames = {
                "demo_a_software_launch.project.json": 1350,
                "demo_b_scientific_explainer.project.json": 1440,
                "demo_c_music_motion.project.json": 600,
            }
            for fname, exp_f in expected_frames.items():
                data = json.loads((demo_dir / fname).read_text(encoding="utf-8"))
                proj = FilmProject.from_dict(data)
                self.assertEqual(proj.validate()["total_frames"], exp_f)

        vb_creative = REPO_ROOT / "benchmarks" / "videobench" / "pilot_creative.json"
        if vb_creative.exists():
            c_data = json.loads(vb_creative.read_text(encoding="utf-8"))
            scenarios = c_data["scenarios"]
            dev = [s for s in scenarios if s["split"] == "dev"]
            prov = [s for s in scenarios if s["split"] == "provisional_agent_authored_eval"]
            self.assertEqual(len(dev), 12)
            self.assertEqual(len(prov), 6)
            self.assertEqual(c_data.get("independent_holdout_status"), "requires_external_authoring")
            for s in scenarios:
                for ref in s["expected_references"]:
                    self.assertTrue((SKILL_ROOT / "references" / ref).exists(), f"Missing ref {ref} in {s['id']}")


if __name__ == "__main__":
    unittest.main()
