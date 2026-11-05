"""The state of one open project that all parts of the editor share."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from . import storage
from .history import History
from .model import Clip, Project
from .player import Player


class Session(QObject):
    changed = Signal()            # the project was edited (and saved)
    live_changed = Signal()       # the project is being changed right now (dragging), not saved yet
    selection_changed = Signal()

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.project = project
        self.history = History(project)
        self.player = Player(project)
        self._selected_id: str | None = None

    # --- selection ----------------------------------------------------------------------------

    @property
    def selected_id(self) -> str | None:
        return self._selected_id

    @property
    def selected_clip(self) -> Clip | None:
        return self.project.find_clip(self._selected_id)

    def select(self, clip_id: str | None) -> None:
        if clip_id != self._selected_id:
            self._selected_id = clip_id
            self.selection_changed.emit()

    # --- editing ------------------------------------------------------------------------------

    def touch(self) -> None:
        """Something changed while dragging: update the preview, but do not save yet."""
        self.player.refresh()
        self.live_changed.emit()

    def commit(self, merge_key: str | None = None) -> None:
        """An edit is finished: save it, add it to the undo history and update everything."""
        storage.save_project(self.project)
        self.history.record(self.project, merge_key)
        self.player.invalidate()
        self.changed.emit()

    def undo(self) -> None:
        self._restore(self.history.undo())

    def redo(self) -> None:
        self._restore(self.history.redo())

    def _restore(self, state: Project | None) -> None:
        if state is None:
            return
        self.project.copy_state_from(state)
        if self._selected_id and self.selected_clip is None:
            self._selected_id = None
            self.selection_changed.emit()
        storage.save_project(self.project)
        self.player.invalidate()
        self.changed.emit()

    def close(self) -> None:
        self.player.shutdown()
