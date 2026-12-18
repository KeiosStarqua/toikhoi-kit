"""Tests for bundled agent skills and skills CLI delegation."""

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toikhoi_kit import skills as skills_module
from toikhoi_kit.cli import app
from toikhoi_kit.skills import (
    Skill,
    find_runner,
    get_skill,
    install_command,
    list_skills,
    run_install,
    skills_text,
)

runner = CliRunner()


def test_bundled_skills_parse_and_render():
    skills = list_skills()
    names = [s.name for s in skills]
    assert names == sorted(names)
    assert "toikhoi-kit" in names
    assert len(skills) >= 5
    for skill in skills:
        assert isinstance(skill, Skill)
        assert skill.description
        assert skill.content.startswith("---\n")
        assert f"name: {skill.name}" in skill.content
    text = skills_text()
    for name in names:
        assert f"name: {name}" in text
    assert get_skill("tk-vocal-harmony").name == "tk-vocal-harmony"
    with pytest.raises(KeyError):
        get_skill("does-not-exist")
    with pytest.raises(KeyError):
        get_skill("../escape")


def test_find_runner_prefers_bunx_and_falls_back_to_npx(monkeypatch):
    monkeypatch.setattr(
        skills_module.shutil,
        "which",
        lambda name: "/bin/bunx" if name == "bunx" else ("/bin/npx" if name == "npx" else None),
    )
    assert find_runner("auto") == ["bunx", "skills"]
    assert find_runner("bunx") == ["bunx", "skills"]
    assert find_runner("npx")[0:2] == ["npx", "-y"]

    monkeypatch.setattr(
        skills_module.shutil,
        "which",
        lambda name: "/bin/npx" if name == "npx" else None,
    )
    assert find_runner("auto") == ["npx", "-y", "skills"]
    with pytest.raises(RuntimeError):
        find_runner("bunx")

    monkeypatch.setattr(skills_module.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError):
        find_runner("auto")


def test_install_command_flags(monkeypatch):
    monkeypatch.setattr(skills_module.shutil, "which", lambda name: "/bin/bunx")
    cmd = install_command(skill="tk-*", agent="opencode", force=True, json_output=True)
    assert cmd[:3] == ["bunx", "skills", "add"]
    assert str(skills_module.SKILLS_DIR) in cmd
    assert "--project" in cmd
    assert cmd[cmd.index("--skill") + 1] == "tk-*"
    assert cmd[cmd.index("--agent") + 1] == "opencode"
    assert str(skills_module.SKILLS_DIR) == str(Path(skills_module.SKILLS_DIR).resolve())
    for flag in ("--copy", "--no-gitignore", "-y", "--force", "--json"):
        assert flag in cmd
    with pytest.raises(ValueError):
        install_command(skill="")
    with pytest.raises(ValueError):
        find_runner("pip")


def test_cli_skills_list_show_and_dry_run():
    result = runner.invoke(app, ["--skills"])
    assert result.exit_code == 0
    assert "# toikhoi-kit agent skills" in result.stdout
    assert "name: toikhoi-kit" in result.stdout

    result = runner.invoke(app, ["skills", "list", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert {item["name"] for item in data} >= {"toikhoi-kit", "tk-rhythm-samples"}

    result = runner.invoke(app, ["skills", "show", "tk-vocal-harmony"])
    assert result.exit_code == 0 and "name: tk-vocal-harmony" in result.stdout

    result = runner.invoke(app, ["skills", "show", "nope"])
    assert result.exit_code == 1

    result = runner.invoke(app, ["skills", "install", "--dry-run"])
    assert result.exit_code == 0
    assert "skills add" in result.stdout and "--project" in result.stdout


def test_cli_skills_install_delegates_to_bunx(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_bunx = bin_dir / "bunx"
    log = tmp_path / "args.log"
    fake_bunx.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$@" > "$FAKE_SKILLS_LOG"\n'
        "mkdir -p .agents/skills/fake\n"
        "touch .agents/skills/fake/SKILL.md\n",
        encoding="utf-8",
    )
    fake_bunx.chmod(0o755)
    project = tmp_path / "project"
    project.mkdir()

    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bin_dir}:{old_path}"
    os.environ["FAKE_SKILLS_LOG"] = str(log)
    try:
        result = runner.invoke(app, ["skills", "install", "--cwd", str(project)])
        assert result.exit_code == 0, result.output
        args = log.read_text(encoding="utf-8").splitlines()
        assert args[:2] == ["skills", "add"]
        assert "--project" in args and "--copy" in args and "--no-gitignore" in args
        assert args[args.index("--skill") + 1] == "*"
        assert (project / ".agents" / "skills" / "fake" / "SKILL.md").is_file()
    finally:
        os.environ["PATH"] = old_path
        os.environ.pop("FAKE_SKILLS_LOG", None)


def test_run_install_errors_without_runner(tmp_path, monkeypatch):
    monkeypatch.setattr(skills_module.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError):
        run_install(project_dir=tmp_path)
    with pytest.raises(ValueError):
        run_install(project_dir=tmp_path / "missing")
