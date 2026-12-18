"""Bundled agent skills and installation via the `skills` CLI.

Skills are Markdown files under ``toikhoi_kit/skills/<name>/SKILL.md`` with YAML
frontmatter (``name``, ``description``). `tk --skills` and `tk skill show` print them;
installing into a project delegates to ``bunx skills add`` (preferred) or
``npx skills add``. The deprecated `skills` command aliases remain during migration.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Skill:
    """One bundled agent skill."""

    name: str
    description: str
    content: str
    path: Path

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "description": self.description,
            "path": str(self.path),
        }


def _parse_skill(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"skill {path} is missing YAML frontmatter")
    parts = text.split("---\n", 2)
    if len(parts) != 3:
        raise ValueError(f"skill {path} has malformed frontmatter")
    meta = yaml.safe_load(parts[1]) or {}
    if not isinstance(meta, dict):
        raise TypeError(f"skill {path} frontmatter must be a mapping")
    name = meta.get("name")
    description = meta.get("description")
    if not isinstance(name, str) or not name:
        raise ValueError(f"skill {path} is missing name")
    if not isinstance(description, str) or not description:
        raise ValueError(f"skill {path} is missing description")
    if path.parent.name != name:
        raise ValueError(f"skill {path}: folder name must match skill name {name!r}")
    return Skill(name=name, description=description, content=text, path=path)


def list_skills() -> list[Skill]:
    """Return every bundled skill, sorted by name."""
    skills: list[Skill] = []
    for entry in sorted(SKILLS_DIR.iterdir(), key=lambda p: p.name):
        if entry.name.startswith("_") or entry.name.startswith("."):
            continue
        skill_file = entry / "SKILL.md"
        if entry.is_dir() and skill_file.is_file():
            skills.append(_parse_skill(skill_file))
    if not skills:
        raise ValueError(f"no skills found in {SKILLS_DIR}")
    return skills


def get_skill(name: str) -> Skill:
    """Look up one bundled skill by name."""
    if not name or "/" in name or "\\" in name or ".." in name:
        raise KeyError(f"invalid skill name: {name!r}")
    for skill in list_skills():
        if skill.name == name:
            return skill
    names = ", ".join(s.name for s in list_skills())
    raise KeyError(f"unknown skill {name!r}; available: {names}")


def skills_text() -> str:
    """Return all bundled skills as Markdown (for `tk --skills`)."""
    lines = [
        "# toikhoi-kit agent skills",
        "",
        "Install into a project with `tk skill install` (uses `bunx skills add`, "
        + "falling back to `npx skills add`).",
        "",
    ]
    for skill in list_skills():
        lines.append(skill.content.rstrip())
        lines.append("")
    return "\n".join(lines)


def find_runner(runtime: str = "auto") -> list[str]:
    """Return the command prefix for the skills CLI, preferring bunx."""
    if runtime not in ("auto", "bunx", "npx"):
        raise ValueError("runtime must be one of: auto, bunx, npx")
    if runtime in ("auto", "bunx"):
        if shutil.which("bunx"):
            return ["bunx", "skills"]
        if runtime == "bunx":
            raise RuntimeError("bunx was not found on PATH")
    if runtime in ("auto", "npx"):
        if shutil.which("npx"):
            return ["npx", "-y", "skills"]
        if runtime == "npx":
            raise RuntimeError("npx was not found on PATH")
    raise RuntimeError("neither bunx nor npx was found on PATH; install Bun or Node.js")


def install_command(
    *,
    source: str | Path | None = None,
    runtime: str = "auto",
    skill: str = "*",
    agent: str | None = None,
    force: bool = False,
    json_output: bool = False,
) -> list[str]:
    """Build the ``skills add`` command for the bundled (or given) source."""
    if not skill or "\x00" in skill:
        raise ValueError("skill must be a skill name or glob")
    if agent is not None and (not agent or "\x00" in agent):
        raise ValueError("agent must be a non-empty name")
    cmd = [
        *find_runner(runtime),
        "add",
        str(source or SKILLS_DIR),
        "--project",
        "--skill",
        skill,
        "-y",
        "--copy",
        "--no-gitignore",
    ]
    if agent:
        cmd.extend(["--agent", agent])
    if force:
        cmd.append("--force")
    if json_output:
        cmd.append("--json")
    return cmd


def run_install(
    *,
    runtime: str = "auto",
    skill: str = "*",
    agent: str | None = None,
    force: bool = False,
    project_dir: str | Path | None = None,
    json_output: bool = False,
) -> int:
    """Run the skills CLI in ``project_dir``; return its exit code."""
    root = Path(project_dir) if project_dir is not None else Path.cwd()
    if not root.is_dir():
        raise ValueError(f"project directory does not exist: {root}")
    cmd = install_command(
        runtime=runtime,
        skill=skill,
        agent=agent,
        force=force,
        json_output=json_output,
    )
    completed = subprocess.run(cmd, cwd=str(root), check=False)
    return int(completed.returncode)


__all__ = [
    "SKILLS_DIR",
    "Skill",
    "find_runner",
    "get_skill",
    "install_command",
    "list_skills",
    "run_install",
    "skills_text",
]
