"""The backend window's list: a row for each backend, the "Other" section of legacy generators, and the add button.

`GeneratorSetupWindow` chooses the rows (`backend_rows.list_rows`) and passes them to `BackendList.show_rows`, then
calls `BackendList.refresh` with each row's state whenever it changes. The list holds no backend state, only what it
last showed, and reports clicks through `row_selected` and `add_clicked`.
"""
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color
from intrapaint.ui.window.generator_setup.backend_list_widgets import BackendRow, STRIP_MARGIN, dim_label
from intrapaint.ui.window.generator_setup.backend_rows import ListRow, display_address
from intrapaint.ui.window.generator_setup.backend_row_state import RowStates
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.backend_list'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


LIST_HEADER = _tr('Image generators')
EMPTY_LIST_TEXT = _tr('No image generators yet. Manual editing works without one.')
NO_BACKEND_IN_USE_TEXT = _tr('No image generator in use')
OTHER_SECTION_TITLE = _tr('Other')
ADD_BACKEND_BUTTON = _tr('+ Add image generator...')
IN_USE_BADGE = _tr('In use')
ROW_SUBTITLE = _tr('{address} · {state}')

# The list's width, in average character widths of its font:
LIST_WIDTH_CHARS = 34


class BackendList(QFrame):
    """Lists Stable Diffusion rows above the collapsible "Other" section, with the add button below."""

    row_selected = Signal(str)
    """The key of the row the user clicked."""
    add_clicked = Signal()

    def __init__(self, other_rows: list[ListRow]) -> None:
        """Builds the list. The "Other" section summarizes `other_rows`, and hides without any."""
        super().__init__()
        self.setAutoFillBackground(True)
        self.setBackgroundRole(QPalette.ColorRole.AlternateBase)
        self.setFixedWidth(self.fontMetrics().averageCharWidth() * LIST_WIDTH_CHARS)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(STRIP_MARGIN, STRIP_MARGIN, STRIP_MARGIN, STRIP_MARGIN)
        layout.setSpacing(4)
        header = QLabel(LIST_HEADER)
        header_font = header.font()
        header_font.setWeight(QFont.Weight.DemiBold)
        header.setFont(header_font)
        layout.addWidget(header)
        self._message = dim_label()
        layout.addWidget(self._message)
        self._row_layout = QVBoxLayout()
        self._row_layout.setContentsMargins(0, 0, 0, 0)
        self._row_layout.setSpacing(2)
        add_layout(layout, self._row_layout)
        layout.addStretch(1)
        other_body = QWidget()
        self._other_layout = QVBoxLayout(other_body)
        self._other_layout.setContentsMargins(0, 0, 0, 0)
        self._other_layout.setSpacing(2)
        self._other_section = PanelSection(OTHER_SECTION_TITLE, other_body, expanded=False)
        self._other_section.set_summary(', '.join(row.name for row in other_rows))
        self._other_section.setVisible(len(other_rows) > 0)
        layout.addWidget(self._other_section)
        self._add_button = QPushButton(ADD_BACKEND_BUTTON)
        set_help_id(self._add_button, HelpIds.WINDOW_IMAGE_GENERATORS_ADD)
        self._add_button.setCheckable(True)
        self._add_button.clicked.connect(self.add_clicked)
        layout.addWidget(self._add_button)
        self._rows: dict[str, ListRow] = {}
        self._row_widgets: dict[str, BackendRow] = {}

    def row_widget(self, key: str) -> BackendRow:
        """Returns a shown row's widget."""
        return self._row_widgets[key]

    def message_text(self) -> str:
        """Returns the message above the rows, or '' while it hides."""
        return self._message.text()

    def set_add_checked(self, checked: bool) -> None:
        """Checks the add button while the add page, or a new install's plan page, shows."""
        self._add_button.setChecked(checked)

    def expand_other(self) -> None:
        """Opens the "Other" section, so its selected row shows."""
        self._other_section.set_expanded(True)

    def show_rows(self, rows: dict[str, ListRow]) -> None:
        """Lists rows in order, rebuilding the row widgets only when the keys or names change. A row with a generator
        goes under "Other"."""
        if [(key, row.name) for key, row in rows.items()] != [(key, row.name) for key, row in self._rows.items()]:
            for widget in self._row_widgets.values():
                widget.setParent(None)
                widget.deleteLater()
            self._row_widgets = {}
            for key, row in rows.items():
                widget = BackendRow(row.key, row.name, row.badge)
                widget.selected.connect(self.row_selected)
                (self._other_layout if row.generator is not None else self._row_layout).addWidget(widget)
                self._row_widgets[key] = widget
        self._rows = dict(rows)

    def refresh(self, states: RowStates, selected_key: str, active_key: str, has_active_generator: bool) -> None:
        """Shows each row's state and the message above the rows. `has_active_generator` is whether IntraPaint has
        reported its generator, which may have no row, yet."""
        for key, widget in self._row_widgets.items():
            row = self._rows[key]
            active = key == active_key
            widget.set_selected(key == selected_key)
            widget.in_use_badge.set_badge_text(IN_USE_BADGE if active else '')
            if row.generator is not None:
                failed = states[key].connect_failure is not None
                widget.dot.set_color(failure_color() if failed else OK_COLOR if active else None)
                widget.subtitle.set_full_text(row.generator.get_description())
            else:
                widget.dot.set_color(states[key].state_color(active, self.palette()))
                widget.subtitle.set_full_text(ROW_SUBTITLE.format(address=display_address(row.url),
                                                                  state=states[key].list_text(active).lower()))
        if not any(row.generator is None for row in self._rows.values()):
            self._message.setText(EMPTY_LIST_TEXT)
        elif has_active_generator and active_key == '':
            self._message.setText(NO_BACKEND_IN_USE_TEXT)
        else:
            self._message.setText('')
        self._message.setVisible(self._message.text() != '')
