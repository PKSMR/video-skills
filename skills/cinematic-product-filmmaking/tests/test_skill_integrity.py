"""Automated Agent Skills spec, progressive disclosure, link, version sync, and portability audit tests."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1]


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

    def test_version_consistency_across_docs_and_evals(self) -> None:
        skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        ver_m = re.search(r'^\s*version:\s*"([^"]+)"\s*$', skill_text, re.M)
        self.assertIsNotNone(ver_m, "SKILL.md missing metadata.version")
        version = ver_m.group(1)

        skill_readme = (SKILL_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"v{version}", skill_readme, "Skill README.md version mismatch")

        changelog = (SKILL_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        top_release = re.search(r"^##\s+v([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)", changelog, re.M)
        self.assertIsNotNone(top_release, "CHANGELOG.md missing top release heading")
        self.assertEqual(top_release.group(1), version, "CHANGELOG.md top version != SKILL.md version")

        for eval_file in ("task_evals.json", "trigger_queries.json"):
            data = json.loads((SKILL_ROOT / "evals" / eval_file).read_text(encoding="utf-8"))
            self.assertEqual(data["version"], version, f"{eval_file} version mismatch")

        repo_readme = REPO_ROOT / "README.md"
        if repo_readme.exists():
            rr_txt = repo_readme.read_text(encoding="utf-8")
            self.assertIn(f"v{version}", rr_txt, "Repo README.md version mismatch")
            self.assertIn(f"| `cinematic-product-filmmaking` | `{version}` |", rr_txt, "Repo README.md skill table version mismatch")

    def test_all_relative_markdown_links_resolve(self) -> None:
        md_files = (
            [SKILL_ROOT / "SKILL.md", SKILL_ROOT / "README.md", SKILL_ROOT / "CHANGELOG.md"]
            + list((SKILL_ROOT / "references").glob("*.md"))
            + list((SKILL_ROOT / "assets" / "templates").glob("*.md"))
        )
        repo_readme = REPO_ROOT / "README.md"
        if repo_readme.exists():
            md_files.append(repo_readme)
        broken: list[tuple[str, str]] = []
        for md in md_files:
            content = md.read_text(encoding="utf-8")
            for raw in re.findall(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)]*)?\)", content):
                if raw.startswith(("http://", "https://", "mailto:", "file://")):
                    continue
                target = (md.parent / raw).resolve()
                if not target.exists():
                    broken.append((str(md), raw))
        self.assertEqual(broken, [], f"Broken relative markdown links: {broken}")

    def test_portability_no_project_specific_leaks_or_secrets(self) -> None:
        forbidden_literals = [
            "autocore",
            "wispr",
            "hinglish",
            "wintervault",
        ]
        forbidden_patterns = [
            ("local_windows_path", re.compile(r"\b[A-Za-z]:\\(?:Users|vid|Projects|Work|Desktop|Documents)\\", re.I)),
            ("local_unix_user_path", re.compile(r"(?:/Users/|/home/)[A-Za-z0-9._-]+")),
            ("secret_key_prefix", re.compile(r"\b(?:sk-proj-|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})")),
            ("cloud_endpoint_hash", re.compile(r"[a-z0-9]{10,}\.(?:cloudfront\.net|execute-api\.[a-z0-9-]+\.amazonaws\.com)", re.I)),
            ("non_reserved_phone", re.compile(r"\+91[6-9]\d{9}\b")),
        ]
        skip_names = {"lessons-learned.md", "CHANGELOG.md", "test_skill_integrity.py"}
        hits: list[tuple[str, int, str]] = []
        for p in sorted(SKILL_ROOT.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts or p.name in skip_names:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(txt.splitlines(), 1):
                lower = line.lower()
                for needle in forbidden_literals:
                    if needle in lower:
                        hits.append((str(p.relative_to(SKILL_ROOT)), idx, needle))
                for label, pattern in forbidden_patterns:
                    if pattern.search(line):
                        hits.append((str(p.relative_to(SKILL_ROOT)), idx, label))
        self.assertEqual(hits, [], f"Unportable project-specific or secret strings detected: {hits}")


if __name__ == "__main__":
    unittest.main()
