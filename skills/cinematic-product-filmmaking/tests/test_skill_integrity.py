"""Automated Agent Skills spec, progressive disclosure, link, and portability audit tests."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]


class SkillIntegrityTests(unittest.TestCase):
    def test_frontmatter_and_progressive_disclosure(self) -> None:
        skill_md = SKILL_ROOT / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 160, "Keep SKILL.md concise with progressive disclosure")

        m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
        self.assertIsNotNone(m, "SKILL.md missing YAML frontmatter")
        fm = m.group(1)

        name_m = re.search(r'^name:\s*"?([a-z0-9-]+)"?\s*$', fm, re.M)
        self.assertIsNotNone(name_m, "Invalid or missing frontmatter name")
        name = name_m.group(1)
        self.assertLessEqual(len(name), 64)
        self.assertEqual(name, "cinematic-product-filmmaking")

        desc_m = re.search(r'^description:\s*"(.+)"\s*$', fm, re.M)
        self.assertIsNotNone(desc_m, "Frontmatter description missing or multi-line")
        desc = desc_m.group(1)
        self.assertGreater(len(desc), 40)
        self.assertLessEqual(len(desc), 1024)

    def test_all_relative_markdown_links_resolve(self) -> None:
        md_files = (
            [SKILL_ROOT / "SKILL.md", SKILL_ROOT / "README.md", SKILL_ROOT / "CHANGELOG.md"]
            + list((SKILL_ROOT / "references").glob("*.md"))
            + list((SKILL_ROOT / "assets" / "templates").glob("*.md"))
        )
        broken: list[tuple[str, str]] = []
        for md in md_files:
            content = md.read_text(encoding="utf-8")
            for raw in re.findall(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)]*)?\)", content):
                if raw.startswith(("http://", "https://", "mailto:", "file://")):
                    continue
                target = (md.parent / raw).resolve()
                if not target.exists():
                    broken.append((str(md.relative_to(SKILL_ROOT)), raw))
        self.assertEqual(broken, [], f"Broken relative markdown links: {broken}")

    def test_portability_no_autocore_or_secrets_outside_retrospective(self) -> None:
        forbidden = ["autocore", "wispr", "hinglish", "+919800", "aiza", "sk-proj-", "2rpar"]
        skip_names = {"lessons-learned.md", "CHANGELOG.md", "test_skill_integrity.py"}
        hits: list[tuple[str, int, str]] = []
        for p in sorted(SKILL_ROOT.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts or p.name in skip_names:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore").lower()
            for idx, line in enumerate(txt.splitlines(), 1):
                for needle in forbidden:
                    if needle in line:
                        hits.append((str(p.relative_to(SKILL_ROOT)), idx, needle))
        self.assertEqual(hits, [], f"Unportable strings outside lessons-learned.md: {hits}")


if __name__ == "__main__":
    unittest.main()
