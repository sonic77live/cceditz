"""Projects are saved as JSON files in the user's application data folder."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .frames import align_project
from .model import Project


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    folder = Path(base) / "CCEditz" / "projects"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _path(project_id: str) -> Path:
    return data_dir() / f"{project_id}.json"


def list_projects() -> list[Project]:
    projects = []
    for file in data_dir().glob("*.json"):
        try:
            projects.append(load_project(file.stem))
        except Exception:  # a damaged file must not break the list
            continue
    return sorted(projects, key=lambda p: p.updated_at, reverse=True)


def load_project(project_id: str) -> Project:
    project = Project.from_dict(json.loads(_path(project_id).read_text(encoding="utf-8")))
    align_project(project)
    return project


def save_project(project: Project) -> None:
    project.updated_at = time.time()
    path = _path(project.id)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(project.to_dict(), indent=1), encoding="utf-8")
    temporary.replace(path)  # a crash while saving never leaves a half-written project


def create_project(name: str) -> Project:
    project = Project(name=name)
    save_project(project)
    return project


def delete_project(project_id: str) -> None:
    _path(project_id).unlink(missing_ok=True)
