"""Loader for installed `coreyhaines31/marketingskills` inside `.claude/skills/`.

Feeds concise, real playbook rules directly into our Python AI agents' system
prompts so every agent follows the installed marketing skills automatically.
"""
from __future__ import annotations

import re
from pathlib import Path

from .config import PROJECT_ROOT

SKILLS_DIR = PROJECT_ROOT / ".claude" / "skills"

AGENT_SKILL_MAP: dict[str, tuple[str, ...]] = {
    "market-researcher": ("customer-research", "competitor-profiling", "offers"),
    "lead-discovery": ("prospecting",),
    "website-audit": ("seo-audit", "cro", "social"),
    "outreach-personalisation": ("cold-email", "copywriting", "sales-enablement"),
}


def load_skill_excerpt(skill_name: str, max_chars: int = 500) -> str:
    path = SKILLS_DIR / skill_name / "SKILL.md"
    if not path.exists():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        # Strip YAML frontmatter so prompts stay clean and dense.
        text = re.sub(r"^---\s.*?\s---\s*", "", text, flags=re.DOTALL).strip()
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text[:max_chars].strip()
    except Exception:
        return ""


def skill_prompt_for_agent(agent_name: str, max_total_chars: int = 1200) -> str:
    skills = AGENT_SKILL_MAP.get(agent_name, ())
    if not skills:
        return ""
    per_skill = max(250, max_total_chars // max(1, len(skills)))
    chunks: list[str] = []
    for name in skills:
        excerpt = load_skill_excerpt(name, max_chars=per_skill)
        if excerpt:
            chunks.append(f"[Skill: {name}]\n{excerpt}")
    return "\n\n".join(chunks)[:max_total_chars]


def installed_skills() -> list[str]:
    if not SKILLS_DIR.exists():
        return []
    return sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").exists())
