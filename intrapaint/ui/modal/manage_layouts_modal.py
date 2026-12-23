"""Popup modal for applying, renaming and deleting saved panel layouts."""
from typing import Callable, Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QDialog, QListWidget, QListWidgetItem, QVBoxLayout, QWidget)

from intrapaint.config.cache import Cache
from intrapaint.help.help_id import set_help_exempt
from intrapaint.ui.modal.dialog_footer import DialogFooter
from intrapaint.ui.modal.layout_name_modal import TITLE_RENAME, prompt_layout_name
from intrapaint.ui.modal.modal_utils import request_confirmation
from intrapaint.ui.dock import saved_layouts
from intrapaint.util.shared_constants import APP_ICON_PATH
from intrapaint.util.rich_text import rich_text_format

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.modal.manage_layouts_modal'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


TITLE_MANAGE = _tr('Manage panel layouts')
BUTTON_APPLY = _tr('Apply layout')
BUTTON_RENAME = _tr('Rename')
BUTTON_DELETE = _tr('Delete')
BUTTON_CLOSE = _tr('Close')
TITLE_CONFIRM_DELETE = _tr('Delete layout?')
MESSAGE_CONFIRM_DELETE = _tr('Delete the layout "{layout_name}"?')


class ManageLayoutsModal(QDialog):
    """Lists the saved layouts, with buttons to apply, rename and delete the selected one."""

    def __init__(self, apply_layout: Callable[[str], None], cache: Cache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cache = cache
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.setWindowTitle(TITLE_MANAGE)
        self.setModal(True)
        self._apply_layout = apply_layout

        layout = QVBoxLayout(self)
        self._list = QListWidget(self)
        set_help_exempt(self._list)
        layout.addWidget(self._list)
        footer = DialogFooter(BUTTON_APPLY, self, cancel_text=BUTTON_CLOSE)
        self._rename_button = footer.add_secondary_button(BUTTON_RENAME)
        set_help_exempt(self._rename_button)
        self._delete_button = footer.add_secondary_button(BUTTON_DELETE, destructive=True)
        set_help_exempt(self._delete_button)
        self._apply_button = footer.confirm_button
        layout.addWidget(footer)

        footer.accepted.connect(self.apply_selected)
        self._rename_button.clicked.connect(self.rename_selected)
        self._delete_button.clicked.connect(self.delete_selected)
        footer.rejected.connect(self.accept)
        self._list.itemDoubleClicked.connect(self._on_item_double_clicked)
        self._list.currentRowChanged.connect(self._on_row_changed)
        self.refresh()

    def refresh(self) -> None:
        """Reloads the list from the saved layouts, keeping the selection where it still exists."""
        selected = self.selected_name()
        self._list.clear()
        self._list.addItems(saved_layouts.layout_names(self._cache))
        names = saved_layouts.layout_names(self._cache)
        if selected in names:
            self._list.setCurrentRow(names.index(selected))
        elif names:
            self._list.setCurrentRow(0)
        self._update_buttons()

    def selected_name(self) -> Optional[str]:
        """Returns the selected layout's name, if any."""
        item = self._list.currentItem()
        return None if item is None else item.text()

    def _on_item_double_clicked(self, _item: QListWidgetItem) -> None:
        self.apply_selected()

    def _on_row_changed(self, _row: int) -> None:
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_selection = self.selected_name() is not None
        for button in (self._apply_button, self._rename_button, self._delete_button):
            button.setEnabled(has_selection)

    def apply_selected(self) -> None:
        """Applies the selected layout and closes the dialog."""
        name = self.selected_name()
        if name is None:
            return
        self.accept()
        self._apply_layout(name)

    def rename_selected(self) -> None:
        """Asks for a new name for the selected layout, confirming before it replaces another layout."""
        name = self.selected_name()
        if name is None:
            return
        new_name = prompt_layout_name(self, TITLE_RENAME, name, set(saved_layouts.layout_names(self._cache)),
                                      allowed_existing=name)
        if new_name is not None and new_name != name:
            saved_layouts.rename_layout(self._cache, name, new_name)
            self.refresh()

    def delete_selected(self) -> None:
        """Deletes the selected layout after one confirmation."""
        name = self.selected_name()
        if name is None:
            return
        if request_confirmation(self, TITLE_CONFIRM_DELETE, rich_text_format(MESSAGE_CONFIRM_DELETE, layout_name=name),
                                discards_work=True):
            saved_layouts.delete_layout(self._cache, name)
            self.refresh()
