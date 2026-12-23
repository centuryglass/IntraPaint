"""View, apply, and update saved Stable Diffusion WebUI prompt info."""
import json
import logging
from typing import Optional, TypeAlias

from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon, QColor, QPalette, QSyntaxHighlighter, QTextCharFormat, QTextDocument
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QLabel, QPushButton, \
    QVBoxLayout, QApplication

from intrapaint.config.cache import Cache
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.input_fields.line_edit import LineEdit
from intrapaint.ui.input_fields.plain_text_edit import PlainTextEdit
from intrapaint.ui.modal.dialog_footer import DialogFooter
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_constants import APP_ICON_PATH

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.window.prompt_style_window'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STYLE_TITLE = _tr('Saved Prompt Styles')
NAME_LABEL = _tr('Name:')
PROMPT_LABEL = _tr('Prompt:')
NEGATIVE_LABEL = _tr('Negative:')
ADD_BUTTON_LABEL = _tr('Add to prompt')
REPLACE_BUTTON_LABEL = _tr('Replace prompt')
SAVE_BUTTON_LABEL = _tr('Save changes')
CLOSE_BUTTON_LABEL = _tr('Close')

PLACEHOLDER = '{prompt}'
PLACEHOLDER_ALPHA = 90

NAME_KEY = 'name'
PROMPT_KEY = 'prompt'
NEGATIVE_KEY = 'negative_prompt'
TextField: TypeAlias = PlainTextEdit | LineEdit


class PlaceholderHighlighter(QSyntaxHighlighter):
    """Marks each `{prompt}` placeholder in a style's text, where WebUI inserts the user's prompt."""

    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)
        self._format = QTextCharFormat()
        self._refresh_colors()

    def _refresh_colors(self) -> None:
        """Takes the placeholder color from the application palette."""
        color = QColor(QApplication.palette().color(QPalette.ColorRole.Highlight))
        color.setAlpha(PLACEHOLDER_ALPHA)
        self._format.setBackground(color)
        self._format.setFontWeight(700)

    def highlightBlock(self, text: Optional[str]) -> None:  # pylint: disable=invalid-name
        """Applies the placeholder format to every placeholder in the block."""
        if not text:
            return
        start = text.find(PLACEHOLDER)
        while start >= 0:
            self.setFormat(start, len(PLACEHOLDER), self._format)
            start = text.find(PLACEHOLDER, start + len(PLACEHOLDER))


class PromptStyleWindow(QDialog):
    """View, apply, and update saved Stable Diffusion WebUI prompt info."""

    should_save_changes = Signal(list)

    def __init__(self, cache: Cache, save_enabled: bool = False) -> None:
        """View, apply, and update saved Stable Diffusion WebUI prompt info."""
        super().__init__()
        self._cache = cache
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.setWindowTitle(STYLE_TITLE)
        self._save_enabled = save_enabled
        self._layout = QVBoxLayout(self)

        self._style_options = []
        for style in cache.get(Cache.STYLES):
            assert isinstance(style, str)
            try:
                self._style_options.append(json.loads(style))
            except json.JSONDecodeError as err:
                logger.error(f'Prompt style parse failed: {err}')

        self._style_list = QListWidget()
        set_help_id(self._style_list, HelpIds.WINDOW_PROMPT_STYLES_STYLE)
        self._style_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._style_list.itemSelectionChanged.connect(self._update_preview)
        for style in self._style_options:
            assert isinstance(style, dict)
            QListWidgetItem(style[NAME_KEY], self._style_list)

        list_row = QHBoxLayout()
        add_layout(self._layout, list_row)
        list_row.addWidget(self._style_list, stretch=1)
        action_column = QVBoxLayout()
        add_layout(list_row, action_column)
        self._append_button = QPushButton(ADD_BUTTON_LABEL)
        set_help_id(self._append_button, HelpIds.WINDOW_PROMPT_STYLES_APPLY)
        self._append_button.clicked.connect(self._append_prompt)
        self._append_button.setEnabled(False)
        action_column.addWidget(self._append_button)
        self._replace_button = QPushButton(REPLACE_BUTTON_LABEL)
        set_help_id(self._replace_button, HelpIds.WINDOW_PROMPT_STYLES_APPLY)
        self._replace_button.clicked.connect(self._replace_prompt)
        self._replace_button.setEnabled(False)
        action_column.addWidget(self._replace_button)
        action_column.addStretch(1)

        name_row = QHBoxLayout()
        add_layout(self._layout, name_row)
        name_row.addWidget(QLabel(NAME_LABEL), stretch=0)
        self._name_box = LineEdit()
        set_help_id(self._name_box, HelpIds.WINDOW_PROMPT_STYLES_STYLE)
        self._name_box.setReadOnly(not save_enabled)
        name_row.addWidget(self._name_box, stretch=1)

        self._layout.addWidget(QLabel(PROMPT_LABEL))
        self._prompt_box = PlainTextEdit()
        set_help_id(self._prompt_box, HelpIds.WINDOW_PROMPT_STYLES_STYLE)
        self._prompt_box.setReadOnly(not save_enabled)
        self._layout.addWidget(self._prompt_box)
        self._layout.addWidget(QLabel(NEGATIVE_LABEL))
        self._negative_box = PlainTextEdit()
        set_help_id(self._negative_box, HelpIds.WINDOW_PROMPT_STYLES_STYLE)
        self._negative_box.setReadOnly(not save_enabled)
        self._layout.addWidget(self._negative_box)

        self._highlighters = [PlaceholderHighlighter(self._prompt_box.document()),
                              PlaceholderHighlighter(self._negative_box.document())]

        text_fields: list[TextField] = [self._name_box, self._prompt_box, self._negative_box]
        for text_field in text_fields:
            text_field.valueChanged.connect(self._update_cached_styles)

        self._save_button: Optional[QPushButton]
        if save_enabled:
            footer = DialogFooter(SAVE_BUTTON_LABEL, self, cancel_text=CLOSE_BUTTON_LABEL)
            self._save_button = footer.confirm_button
            self._save_button.setEnabled(False)
            footer.accepted.connect(lambda: self.should_save_changes.emit(self._style_options))
        else:
            footer = DialogFooter(CLOSE_BUTTON_LABEL, self, cancel_text=None)
            self._save_button = None
            footer.accepted.connect(self.close)
        footer.rejected.connect(self.close)
        self._layout.addWidget(footer)

    def _get_selected_style(self) -> Optional[dict[str, str]]:
        index = self._style_list.currentRow()
        if index < 0:
            return None
        return self._style_options[index]

    def _append_prompt(self) -> None:
        selected = self._get_selected_style()
        if selected is None:
            return
        cache = self._cache
        prompt = cache.get(Cache.PROMPT)
        cache.set(Cache.PROMPT, f'{prompt} {selected[PROMPT_KEY]}')
        negative = cache.get(Cache.NEGATIVE_PROMPT)
        cache.set(Cache.NEGATIVE_PROMPT, f'{negative} {selected[NEGATIVE_KEY]}')

    def _replace_prompt(self) -> None:
        selected = self._get_selected_style()
        if selected is None:
            return
        cache = self._cache
        cache.set(Cache.PROMPT, selected[PROMPT_KEY])
        cache.set(Cache.NEGATIVE_PROMPT, selected[NEGATIVE_KEY])

    def _update_preview(self) -> None:
        selected = self._get_selected_style()
        self._append_button.setEnabled(selected is not None)
        self._replace_button.setEnabled(selected is not None)
        text_fields: list[TextField] = [self._name_box, self._prompt_box, self._negative_box]
        field_keys = (NAME_KEY, PROMPT_KEY, NEGATIVE_KEY)
        if selected is None:
            for box in text_fields:
                box.valueChanged.disconnect(self._update_cached_styles)
                box.setValue('')
                box.setReadOnly(True)
                box.valueChanged.connect(self._update_cached_styles)
        else:
            for box, key in zip(text_fields, field_keys):
                box.valueChanged.disconnect(self._update_cached_styles)
                if self._save_enabled:
                    box.setReadOnly(False)
                box.setValue(selected[key])
                box.valueChanged.connect(self._update_cached_styles)

    def _update_cached_styles(self) -> None:
        selected = self._get_selected_style()
        if selected is None:
            return

        text_fields: list[TextField] = [self._name_box, self._prompt_box, self._negative_box]
        field_keys = (NAME_KEY, PROMPT_KEY, NEGATIVE_KEY)
        for box, key in zip(text_fields, field_keys):
            field_value = box.value()
            current_value = selected[key]
            if current_value != field_value:
                if self._save_button is not None:
                    self._save_button.setEnabled(True)
                selected[key] = field_value
