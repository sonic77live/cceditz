"""The start window: your projects."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from .. import storage


class ProjectsWindow(QWidget):
    open_project = Signal(object)  # Project

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CCEditz")
        self.resize(760, 560)

        kicker = QLabel("VIDEO EDITOR")
        kicker.setObjectName("heading")
        kicker.setStyleSheet("color: #7c6cff;")
        title = QLabel("Projects")
        title.setObjectName("title")
        new = QPushButton("+ New project")
        new.setObjectName("primary")
        new.clicked.connect(self.new_project)

        head = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(0)
        column.addWidget(kicker)
        column.addWidget(title)
        head.addLayout(column, 1)
        head.addWidget(new, 0, Qt.AlignmentFlag.AlignBottom)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self.open_selected())
        self.empty = QLabel("No projects yet. Create one to get started.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.open_button = QPushButton("Open")
        self.rename_button = QPushButton("Rename")
        self.delete_button = QPushButton("Delete")
        self.open_button.clicked.connect(self.open_selected)
        self.rename_button.clicked.connect(self.rename)
        self.delete_button.clicked.connect(self.delete)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for b in (self.rename_button, self.delete_button, self.open_button):
            buttons.addWidget(b)
        self.list.itemSelectionChanged.connect(self._selection)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 32, 40, 28)
        layout.setSpacing(16)
        layout.addLayout(head)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.empty, 1)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for project in storage.list_projects():
            edited = datetime.fromtimestamp(project.updated_at).strftime("%d %b %Y, %H:%M")
            item = QListWidgetItem(f"{project.name}\nEdited {edited}  ·  {project.width}×{project.height}, {project.fps} fps")
            item.setData(Qt.ItemDataRole.UserRole, project.id)
            item.setSizeHint(QSize(0, 56))
            self.list.addItem(item)
        self.list.setVisible(self.list.count() > 0)
        self.empty.setVisible(self.list.count() == 0)
        self._selection()

    def _selection(self) -> None:
        has = bool(self.list.selectedItems())
        for b in (self.open_button, self.rename_button, self.delete_button):
            b.setEnabled(has)

    def _selected_id(self) -> str | None:
        items = self.list.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def new_project(self) -> None:
        name, ok = QInputDialog.getText(self, "New project", "Project name:")
        if ok and name.strip():
            self.open_project.emit(storage.create_project(name.strip()))

    def open_selected(self) -> None:
        project_id = self._selected_id()
        if project_id:
            self.open_project.emit(storage.load_project(project_id))

    def rename(self) -> None:
        project_id = self._selected_id()
        if not project_id:
            return
        project = storage.load_project(project_id)
        name, ok = QInputDialog.getText(self, "Rename project", "Project name:", text=project.name)
        if ok and name.strip():
            project.name = name.strip()
            storage.save_project(project)
            self.refresh()

    def delete(self) -> None:
        project_id = self._selected_id()
        if not project_id:
            return
        project = storage.load_project(project_id)
        answer = QMessageBox.question(self, "Delete project", f"Delete \"{project.name}\"? Your media files are not touched.")
        if answer == QMessageBox.StandardButton.Yes:
            storage.delete_project(project_id)
            self.refresh()
