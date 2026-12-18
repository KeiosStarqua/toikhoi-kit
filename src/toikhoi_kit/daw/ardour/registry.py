"""Persistent registry of Ardour projects opened or registered through tk."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .session import ArdourSession


@dataclass(frozen=True)
class ArdourProject:
    """Named Ardour project entry stored in the CLI registry."""

    name: str
    session_file: Path


def registry_path() -> Path:
    """Return the user registry path, honoring ``XDG_CONFIG_HOME``."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "toikhoi-kit" / "ardour-projects.json"


class ArdourProjectRegistry:
    """JSON-backed map of project names to absolute ``.ardour`` files."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else registry_path()
        self._projects: dict[str, Path] = {}
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid registry JSON at {self.path}: {exc}") from exc
        projects = raw.get("projects") if isinstance(raw, dict) else raw
        if not isinstance(projects, list):
            raise TypeError("registry JSON must contain a 'projects' list")
        for entry in projects:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("name"), str)
                or not isinstance(entry.get("session_file"), str)
            ):
                raise TypeError("registry projects must have string 'name' and 'session_file'")
            self._projects[entry["name"]] = Path(entry["session_file"])

    def all(self) -> list[ArdourProject]:
        """Return registered projects in insertion order."""
        return [ArdourProject(name, file) for name, file in self._projects.items()]

    def get(self, name: str) -> ArdourProject | None:
        """Return one project by registered name, if present."""
        session_file = self._projects.get(name)
        return ArdourProject(name, session_file) if session_file is not None else None

    def resolve(self, name: str) -> Path | None:
        """Resolve a registered project name to its session file."""
        return self._projects.get(name)

    def register(
        self,
        session: ArdourSession | str | Path,
        *,
        name: str | None = None,
        overwrite: bool = False,
    ) -> ArdourProject:
        """Register a session under ``name`` (defaults to the session's XML name)."""
        sess = session if isinstance(session, ArdourSession) else ArdourSession(session)
        target = sess.file.resolve()
        project_name = (name if name is not None else sess.name).strip()
        if not project_name:
            raise ValueError("project name must not be empty")
        if "/" in project_name or os.sep in project_name:
            raise ValueError("project name must not contain path separators")
        existing = self._projects.get(project_name)
        if existing is not None and existing != target and not overwrite:
            raise ValueError(
                f"project {project_name!r} is already registered at {existing}; "
                "use --name or --force"
            )
        self._projects[project_name] = target
        self.save()
        return ArdourProject(project_name, target)

    def record_opened(self, session: ArdourSession | str | Path) -> ArdourProject:
        """Persist a project opened in the GUI, preserving an existing name for the file."""
        sess = session if isinstance(session, ArdourSession) else ArdourSession(session)
        target = sess.file.resolve()
        for project_name, session_file in self._projects.items():
            if session_file == target:
                return ArdourProject(project_name, session_file)
        base = sess.name.strip() or sess.session_dir.name
        project_name = base
        suffix = 2
        while project_name in self._projects:
            project_name = f"{base}-{suffix}"
            suffix += 1
        self._projects[project_name] = target
        self.save()
        return ArdourProject(project_name, target)

    def save(self) -> Path:
        """Atomically write the registry JSON, returning its path."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "projects": [
                {"name": name, "session_file": str(session_file)}
                for name, session_file in self._projects.items()
            ]
        }
        tmp_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_name = handle.name
                json.dump(payload, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
            raise
        return self.path


__all__ = ["ArdourProject", "ArdourProjectRegistry", "registry_path"]
