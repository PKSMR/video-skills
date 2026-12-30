"""Regression tests for Cinematic Energy Direction, Beat-Driven Planning & Selective Invalidation (rc.3)."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills import ValidationError
from video_skills.schema import DeliverySpec, FilmProject, SceneSpec
from video_skills.state import ProjectStore, compute_scene_fingerprint
from video_skills.timing import FrameRate, RationalTime


class TestCinematicEnergyAndBeatPlanning(unittest.TestCase):
    def test_scene_beats_and_energy_profile_backward_compat_and_selective_invalidation(self) -> None:
        fps = FrameRate(30, 1)
        # Reject invalid beat timing and duplicate beat IDs
        with self.assertRaises(ValidationError):
            SceneSpec(
                "s1", "Bad Beat", RationalTime.from_frames(90, fps),
                beats=({"beat_id": "b1", "start_s": 2.0, "end_s": 1.0},),
            )
        with self.assertRaises(ValidationError):
            SceneSpec(
                "s1", "Dup Beat", RationalTime.from_frames(90, fps),
                beats=({"beat_id": "b1", "start_s": 0.0, "end_s": 1.0}, {"beat_id": "b1", "start_s": 1.0, "end_s": 2.0}),
            )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            tools = {"ffmpeg": "7.1"}
            # Legacy project without beats/energy_profile omits those keys in to_dict()
            p_legacy = FilmProject(
                project_id="beat_compat",
                title="Beat Compat",
                delivery=DeliverySpec(1920, 1080, fps),
                scenes=[
                    SceneSpec("s1", "Act I", RationalTime.from_frames(120, fps)),
                    SceneSpec("s2", "Act II", RationalTime.from_frames(120, fps)),
                ],
            )
            self.assertNotIn("beats", p_legacy.scenes[0].to_dict())
            self.assertNotIn("energy_profile", p_legacy.scenes[0].to_dict())

            # Beat-enabled project round-trips and selectively invalidates ONLY the edited scene
            p_v1 = FilmProject(
                project_id="beat_proj",
                title="Beat Project",
                delivery=DeliverySpec(1920, 1080, fps),
                scenes=[
                    SceneSpec(
                        "s1", "Hook", RationalTime.from_frames(120, fps),
                        energy_profile="urgent_and_dramatic",
                        beats=(
                            {"beat_id": "b1", "start_s": 0.0, "end_s": 1.5, "shot_scale": "macro", "motion": "anticipation_snap"},
                            {"beat_id": "b2", "start_s": 1.5, "end_s": 4.0, "shot_scale": "wide", "motion": "camera_pullback"},
                        ),
                    ),
                    SceneSpec("s2", "Resolve", RationalTime.from_frames(120, fps), energy_profile="premium_and_confident"),
                ],
            )
            store = ProjectStore(ws / "film.project.json", ws)
            store.create(p_v1)
            loaded = store.load()
            self.assertEqual(loaded.scenes[0].energy_profile, "urgent_and_dramatic")
            self.assertEqual(len(loaded.scenes[0].beats), 2)

            fp_s1_v1, _ = compute_scene_fingerprint(loaded, "s1", ws, tools)
            fp_s2_v1, _ = compute_scene_fingerprint(loaded, "s2", ws, tools)

            # Edit one beat in s1 -> s1 invalidates, s2 stays byte-identical
            p_v2 = FilmProject.from_dict(loaded.to_dict())
            s1_d = p_v2.scenes[0].to_dict()
            s1_d["beats"][1]["shot_scale"] = "close_up"
            p_v2 = FilmProject(
                project_id=p_v2.project_id,
                title=p_v2.title,
                delivery=p_v2.delivery,
                scenes=[SceneSpec.from_dict(s1_d), p_v2.scenes[1]],
            )
            fp_s1_v2, _ = compute_scene_fingerprint(p_v2, "s1", ws, tools)
            fp_s2_v2, _ = compute_scene_fingerprint(p_v2, "s2", ws, tools)
            self.assertNotEqual(fp_s1_v1, fp_s1_v2)
            self.assertEqual(fp_s2_v1, fp_s2_v2)

    def test_cinematic_energy_reference_covers_profiles_and_anti_metric_discipline(self) -> None:
        ref = (SKILL_ROOT / "references" / "cinematic-energy-direction.md").read_text(encoding="utf-8")
        for profile in (
            "Quiet & Intimate",
            "Premium & Confident",
            "Curious & Exploratory",
            "Intelligent & Precise",
            "Playful & Expressive",
            "Urgent & Dramatic",
            "Bold & High-Impact",
            "Experimental & Music-Driven",
            "Epic & Emotionally Expansive",
        ):
            self.assertIn(profile, ref)
        self.assertIn("Music-First", ref)
        self.assertIn("Narration-First", ref)
        self.assertIn("Visual-Action-First", ref)
        self.assertIn("Audiovisual Beat Sheet", ref)
        self.assertIn("fake \"energy score\"", ref)


if __name__ == "__main__":
    unittest.main()
