"""Undo / redo: a list of project snapshots (JSON strings). Every change adds one."""

from __future__ import annotations

import json
import time

from .model import Project

LIMIT = 200


class History:
    def __init__(self, project: Project) -> None:
        self._snapshots = [self._dump(project)]
        self._index = 0
        self._last_key: str | None = None
        self._last_time = 0.0

    @staticmethod
    def _dump(project: Project) -> str:
        data = project.to_dict()
        data.pop("updated_at", None)  # saving changes this, it is not an edit
        return json.dumps(data, sort_keys=True)

    def record(self, project: Project, merge_key: str | None = None) -> None:
        """Remembers the current state. Records with the same `merge_key` less than a second apart
        (typing in a number field) replace each other, so they undo as one step."""
        snapshot = self._dump(project)
        if snapshot == self._snapshots[self._index]:
            return
        del self._snapshots[self._index + 1 :]  # a new change drops the redo steps
        now = time.monotonic()
        if merge_key and merge_key == self._last_key and now - self._last_time < 1.0 and self._index > 0:
            self._snapshots[self._index] = snapshot
        else:
            self._snapshots.append(snapshot)
            self._index += 1
            if len(self._snapshots) > LIMIT:
                self._snapshots.pop(0)
                self._index -= 1
        self._last_key = merge_key
        self._last_time = now

    def undo(self) -> Project | None:
        self._last_key = None
        if self._index == 0:
            return None
        self._index -= 1
        return self._load(self._snapshots[self._index])

    def redo(self) -> Project | None:
        self._last_key = None
        if self._index >= len(self._snapshots) - 1:
            return None
        self._index += 1
        return self._load(self._snapshots[self._index])

    @staticmethod
    def _load(snapshot: str) -> Project:
        return Project.from_dict(json.loads(snapshot))
