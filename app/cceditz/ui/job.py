"""Runs a function in a background thread and reports back to the interface thread with signals."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


class Job(QThread):
    done = Signal(object)       # the return value
    failed = Signal(str)        # an error message
    progress = Signal(object)   # whatever the function passes to its `report` callback (a number or a text)

    def __init__(self, function: Callable[[Callable[[object], None]], object]) -> None:
        super().__init__()
        self._function = function

    def run(self) -> None:
        try:
            result = self._function(self.progress.emit)
        except Exception as error:  # shown to the user
            self.failed.emit(str(error) or error.__class__.__name__)
        else:
            self.done.emit(result)
