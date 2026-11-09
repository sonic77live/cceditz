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
    mask_changed = Signal()       # another mask was chosen for editing in the viewer

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.project = project
        self.history = History(project)
        self.player = Player(project)
        self._selected_ids: list[str] = []  # the last one is the main clip: the one whose values the panels show
        self._mask_id: str | None = None    # the mask being edited (shown with handles in the preview)

    # --- selection ----------------------------------------------------------------------------

    @property
    def selected_id(self) -> str | None:
        """The main selected clip (the one clicked last)."""
        return self._selected_ids[-1] if self._selected_ids else None

    @property
    def selected_ids(self) -> list[str]:
        return list(self._selected_ids)

    @property
    def selected_clip(self) -> Clip | None:
        return self.project.find_clip(self.selected_id)

    @property
    def selected_clips(self) -> list[Clip]:
        found = (self.project.find_clip(i) for i in self._selected_ids)
        return [c for c in found if c is not None]

    @property
    def selected_mask(self):
        """The mask being edited, if it still belongs to the main selected clip."""
        clip = self.selected_clip
        return next((m for m in clip.masks if m.id == self._mask_id), None) if clip else None

    def select_mask(self, mask_id: str | None) -> None:
        if mask_id != self._mask_id:
            self._mask_id = mask_id
            self.mask_changed.emit()

    def select(self, clip_id: str | None) -> None:
        self.select_many([clip_id] if clip_id else [])

    def select_many(self, clip_ids: list[str]) -> None:
        """Selects exactly these clips; the last one becomes the main clip."""
        ids = list(dict.fromkeys(clip_ids))
        if ids != self._selected_ids:
            self._selected_ids = ids
            self._mask_id = None
            self.selection_changed.emit()
            self.mask_changed.emit()

    def toggle(self, clip_id: str) -> None:
        """Adds a clip to the selection, or takes it out when it is already in."""
        if clip_id in self._selected_ids:
            self.select_many([i for i in self._selected_ids if i != clip_id])
        else:
            self.select_many([*self._selected_ids, clip_id])

    # --- editing ------------------------------------------------------------------------------

    def touch(self) -> None:
        """Something changed while dragging: update the preview, but do not save yet."""
        self.player.refresh()
        self.live_changed.emit()

    def commit(self, merge_key: str | None = None) -> None:
        """An edit is finished: save it, add it to the undo history and update everything."""
        self.project.fit_lanes()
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
        alive = [i for i in self._selected_ids if self.project.find_clip(i) is not None]
        if alive != self._selected_ids:
            self._selected_ids = alive
            self.selection_changed.emit()
        storage.save_project(self.project)
        self.player.invalidate()
        self.changed.emit()

    def close(self) -> None:
        self.player.shutdown()
