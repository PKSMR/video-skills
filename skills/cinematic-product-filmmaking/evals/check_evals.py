"""Validate trigger query coverage, version sync, and task evaluation schemas against SKILL.md frontmatter."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    skill_text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    desc_m = re.search(r'^description:\s*"(.+)"\s*$', skill_text, re.M)
    assert desc_m, "Missing SKILL.md frontmatter description"
    desc = desc_m.group(1).lower()

    ver_m = re.search(r'^\s*version:\s*"([^"]+)"\s*$', skill_text, re.M)
    assert ver_m, "Missing SKILL.md metadata.version"
    skill_ver = ver_m.group(1)

    triggers = json.loads((ROOT / "evals" / "trigger_queries.json").read_text(encoding="utf-8"))
    assert triggers["version"] == skill_ver, f"trigger_queries.json version {triggers['version']} != SKILL.md {skill_ver}"
    queries = triggers["queries"]
    pos = [q for q in queries if q["should_trigger"]]
    neg = [q for q in queries if not q["should_trigger"]]
    assert len(queries) >= 24, f"Expected >= 24 trigger queries, got {len(queries)}"
    assert len(pos) >= 12 and len(neg) >= 10, "Need balanced positive & negative trigger cases"
    assert len({q["id"] for q in queries}) == len(queries), "Duplicate trigger query IDs"

    # Lexical smoke check: confirm key positive intent concepts exist in frontmatter description
    expected_desc_concepts = ["launch", "demo", "hackathon", "pitch", "documentary", "explainer", "remotion", "revis"]
    missing_concepts = [c for c in expected_desc_concepts if c not in desc]
    assert not missing_concepts, f"Frontmatter missing key trigger terms: {missing_concepts}"

    tasks = json.loads((ROOT / "evals" / "task_evals.json").read_text(encoding="utf-8"))
    assert tasks["version"] == skill_ver, f"task_evals.json version {tasks['version']} != SKILL.md {skill_ver}"
    scenarios = tasks["scenarios"]
    assert len(scenarios) >= 10, f"Expected >= 10 task eval scenarios, got {len(scenarios)}"
    ids = {s["id"] for s in scenarios}
    assert len(ids) == len(scenarios), "Duplicate scenario IDs"

    print(json.dumps({
        "ok": True,
        "version": skill_ver,
        "trigger_queries_total": len(queries),
        "should_trigger_count": len(pos),
        "should_not_trigger_count": len(neg),
        "task_eval_scenarios": len(scenarios),
        "frontmatter_description_len": len(desc),
        "note": "Lexical/schema validation passed. True LLM routing & live A/B comparison require running fresh agent sessions."
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
