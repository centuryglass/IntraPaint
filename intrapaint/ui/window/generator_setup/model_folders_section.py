"""The backend page's Models section body: the model folders a launchable ComfyUI reads, and its checkpoint count.

For a launchable install it lists the install's own models folder, the chosen folders of other installs and the
folders detection suggests, and reports each change to the chosen list. For any other backend it shows the count
only. The backend window saves the list to the entry and runs the detection that the suggestions come from.
"""
from functools import partial
from typing import Any, Mapping, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from sd_backend_client import ModelFolderLayout, ModelSource

from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_PATH_KEY
from intrapaint.controller.image_generation.backend_install.model_folders import contains_source, folder_source, \
    install_model_sources, model_folder_item, own_models_folder
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.window.generator_setup.backend_list_widgets import Badge, dim_label
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.model_folders_section'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


LAYOUT_LABELS = {
    ModelFolderLayout.WEBUI: _tr('Forge/A1111'),
    ModelFolderLayout.COMFYUI: _tr('ComfyUI'),
    ModelFolderLayout.STABILITY_MATRIX: _tr('Stability Matrix'),
}
OWN_FOLDER_TEXT = _tr('{path} · this install')
SHARED_FOLDER_TEXT = _tr('{path} · {layout}, read in place')
REMOVE_TOOLTIP = _tr('Stop using this folder')
SUGGESTED_BADGE = _tr('Suggested')
SUGGESTION_TEXT = _tr('{layout} models folder found: {path}')
ADD_SUGGESTION_BUTTON = _tr('Add')
ADD_FOLDER_BUTTON = _tr('Add folder...')
ADD_FOLDER_TOOLTIP = _tr("Use models from another install's models folder, without copying them")
CHOOSE_FOLDER_TITLE = _tr('Choose a models folder')
RESTART_NOTE = _tr('Folder changes apply when ComfyUI restarts.')
SCANNING_TEXT = _tr('Looking for other models folders...')
NO_LAYOUT_MESSAGE = _tr('No models folder was found in {path}. Choose a Forge, A1111, ComfyUI or Stability Matrix '
                        'models folder, or the install that holds it.')
ALREADY_USED_MESSAGE = _tr('ComfyUI already reads {path}.')
COUNT_UNKNOWN_TEXT = _tr('The checkpoint count shows once the image generator answers.')
OTHER_BACKEND_TEXT = _tr('Add models where this image generator runs, then restart it.')


def checkpoint_text(count: int) -> str:
    """Returns how many checkpoints a backend lists, as the section shows it."""
    return _tr('%n checkpoint(s)', None, count)


def models_summary(count: Optional[int], folder_count: Optional[int]) -> str:
    """Returns the Models section's summary: the checkpoint count, and for a launchable install, how many folders
    ComfyUI reads. Empty while both are unknown."""
    folders = None if folder_count is None else _tr('%n folder(s)', None, folder_count)
    if count is None:
        return folders or ''
    if folders is None:
        return checkpoint_text(count)
    return _tr('{checkpoints} in {folders}').format(checkpoints=checkpoint_text(count), folders=folders)


def choose_directory(parent: QWidget) -> str:
    """Asks the user for a folder, returning '' if they cancel. Tests replace it."""
    return QFileDialog.getExistingDirectory(parent, CHOOSE_FOLDER_TITLE)


class ModelFolders(QWidget):
    """Shows the model folders of a saved backend's install, or its checkpoint count, and reports changes."""

    folders_changed = Signal(list)
    """The `model_folders` items the user chose, in order."""

    def __init__(self) -> None:
        super().__init__()
        self._install: Mapping[str, Any] = {}
        self._chosen: list[ModelSource] = []
        self._shown: Optional[tuple] = None
        set_help_id(self, HelpIds.WINDOW_IMAGE_GENERATORS_MODEL_FOLDERS, covers_children=True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 4, 0, 4)
        self._layout.setSpacing(4)
        self._count_label = dim_label()
        self._layout.addWidget(self._count_label)
        self._rows = QVBoxLayout()
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(2)
        add_layout(self._layout, self._rows)
        self._row_widgets: list[QWidget] = []
        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.message_label.setVisible(False)
        self._layout.addWidget(self.message_label)
        self._button_row = QWidget()
        button_layout = QHBoxLayout(self._button_row)
        button_layout.setContentsMargins(0, 0, 0, 0)
        self.add_folder_button = QPushButton(ADD_FOLDER_BUTTON)
        self.add_folder_button.setToolTip(ADD_FOLDER_TOOLTIP)
        self.add_folder_button.clicked.connect(self._choose_folder)
        button_layout.addWidget(self.add_folder_button)
        button_layout.addStretch(1)
        self._restart_note = dim_label(RESTART_NOTE)
        button_layout.addWidget(self._restart_note)
        self._layout.addWidget(self._button_row)

    @property
    def chosen(self) -> list[ModelSource]:
        """The folders of other installs the shown install reads."""
        return list(self._chosen)

    def row_texts(self) -> list[str]:
        """Returns the text of each folder and suggestion row, in order."""
        return [widget.accessibleName() for widget in self._row_widgets]

    def row_buttons(self) -> list[Optional[QPushButton]]:
        """Returns each row's button, or None for a row without one, in `row_texts` order."""
        return [widget.findChild(QPushButton) for widget in self._row_widgets]

    def show_backend(self, install: Optional[Mapping[str, Any]], launchable: bool, checkpoint_count: Optional[int],
                     suggestions: Optional[list[ModelSource]]) -> None:
        """Shows a backend: its folders and suggestions if `launchable`, otherwise its count. `suggestions` is None
        until the window's scan finishes. Rows are rebuilt only when what they show changes."""
        install = install or {}
        path = install.get(INSTALL_PATH_KEY)
        own = own_models_folder(path) if launchable and isinstance(path, str) and path else None
        chosen = install_model_sources(install) if launchable else []
        shown_suggestions = [source for source in suggestions or [] if not contains_source(chosen, source.path)]
        if checkpoint_count is not None:
            self._count_label.setText(checkpoint_text(checkpoint_count))
        else:
            self._count_label.setText(COUNT_UNKNOWN_TEXT)
        self._count_label.setVisible(not launchable or checkpoint_count is None)
        self._button_row.setVisible(launchable)
        shown = (launchable, own, tuple(chosen), suggestions is None, tuple(shown_suggestions))
        if shown == self._shown:
            return
        if self._install is not install:
            self.message_label.setVisible(False)
        self._install = install
        self._chosen = chosen
        self._shown = shown
        for widget in self._row_widgets:
            widget.setParent(None)
            widget.deleteLater()
        self._row_widgets = []
        if not launchable:
            self._add_row(dim_label(OTHER_BACKEND_TEXT), OTHER_BACKEND_TEXT)
            return
        if own is not None:
            text = OWN_FOLDER_TEXT.format(path=own)
            self._add_row(QLabel(text), text)
        for source in chosen:
            text = SHARED_FOLDER_TEXT.format(path=source.path, layout=LAYOUT_LABELS[source.layout])
            button = QPushButton('✕')
            button.setToolTip(REMOVE_TOOLTIP)
            button.setAccessibleName(REMOVE_TOOLTIP)
            button.clicked.connect(held_weakly(partial(self._remove, source)))
            self._add_row(QLabel(text), text, button=button)
        if suggestions is None:
            self._add_row(dim_label(SCANNING_TEXT), SCANNING_TEXT)
        for source in shown_suggestions:
            text = SUGGESTION_TEXT.format(layout=LAYOUT_LABELS[source.layout], path=source.path)
            button = QPushButton(ADD_SUGGESTION_BUTTON)
            button.clicked.connect(held_weakly(partial(self._add, source)))
            self._add_row(dim_label(text), text, Badge(SUGGESTED_BADGE, accent=True), button)

    def _add_row(self, label: QLabel, text: str, badge: Optional[QLabel] = None,
                 button: Optional[QPushButton] = None) -> None:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        if badge is not None:
            layout.addWidget(badge)
        label.setWordWrap(True)
        layout.addWidget(label, stretch=1)
        if button is not None:
            layout.addWidget(button)
        row.setAccessibleName(text)
        self._rows.addWidget(row)
        self._row_widgets.append(row)

    def _show_message(self, message: str) -> None:
        self.message_label.setText(message)
        self.message_label.setVisible(True)

    def _emit(self, sources: list[ModelSource]) -> None:
        self.message_label.setVisible(False)
        self.folders_changed.emit([model_folder_item(source) for source in sources])

    def _add(self, source: ModelSource, *_args) -> None:
        if not contains_source(self._chosen, source.path):
            self._emit([*self._chosen, source])

    def _remove(self, source: ModelSource, *_args) -> None:
        self._emit([chosen for chosen in self._chosen if chosen != source])

    def _choose_folder(self) -> None:
        folder = choose_directory(self)
        if folder == '':
            return
        source = folder_source(folder)
        if source is None:
            self._show_message(NO_LAYOUT_MESSAGE.format(path=folder))
            return
        path = self._install.get(INSTALL_PATH_KEY)
        own = [ModelSource(own_models_folder(path), ModelFolderLayout.COMFYUI)] if isinstance(path, str) and path \
            else []
        if contains_source([*own, *self._chosen], source.path):
            self._show_message(ALREADY_USED_MESSAGE.format(path=source.path))
            return
        self._add(source)
