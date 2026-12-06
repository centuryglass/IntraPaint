"""Tests the Layer menu's actions and enable checks, with an image stack and no `AppController`."""
from unittest.mock import patch

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menu_requirements import met_requirements
from intrapaint.controller.menus.layer_menu import LayerMenu, MENU_LAYER
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.panel.layer_ui.layer_panel import LayerPanel
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from test.base_test_case import IntraPaintTestCase


class LayerMenuTest(IntraPaintTestCase):
    """Tests `LayerMenu`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        self.image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.menu = LayerMenu(self.app_state, self.window, self.image_stack, KeyConfig())
        self.menu.build_menus()
        self.app_state.set_app_state(APP_STATE_EDITING)

    def _refresh(self) -> None:
        self.menu.update_required_actions(met_requirements(self.image_stack), APP_STATE_EDITING)
        self.menu.refresh_actions()

    def test_menu_layout(self) -> None:
        """The menu holds the layer actions, the Stack and Transform submenus and their separators."""
        actions = self.menu.menu_actions(MENU_LAYER)
        self.assertEqual(len([action for action in actions if action.menu() is not None]), 2)
        self.assertEqual(len([action for action in actions if action.isSeparator()]), 3)

    def test_new_layer_and_group(self) -> None:
        """The new layer and new group actions each add a layer to the image."""
        count = len(self.image_stack.layer_stack.child_layers)
        self.menu.new_layer()
        self.menu.new_layer_group()
        self.assertEqual(len(self.image_stack.layer_stack.child_layers), count + 2)

    def test_merge_down_checks_next_layer(self) -> None:
        """Merge down is disabled on the bottom layer and enabled when a mergeable layer is below."""
        merge_action = self.menu.get_action_for_method(self.menu.merge_layer_down)
        self._refresh()
        self.assertFalse(merge_action.isEnabled())
        top = self.image_stack.create_layer('top', layer_parent=self.image_stack.layer_stack, layer_index=0)
        self.image_stack.active_layer = top
        self._refresh()
        self.assertTrue(merge_action.isEnabled())

    def test_plural_labels_follow_selection(self) -> None:
        """Duplicate and delete show the layer count while several layers are selected."""
        root = self.image_stack.layer_stack
        lower = self.image_stack.create_layer('lower', layer_parent=root, layer_index=0)
        upper = self.image_stack.create_layer('upper', layer_parent=root, layer_index=0)
        copy_action = self.menu.get_action_for_method(self.menu.copy_layer)
        single_text = copy_action.text()
        self.image_stack.select_layers([upper, lower], upper)
        self._refresh()
        self.assertEqual(copy_action.text(), 'Duplicate 2 layers')
        self.image_stack.select_layers([upper], upper)
        self._refresh()
        self.assertEqual(copy_action.text(), single_text)

    def test_merge_all_visible_needs_two_layers(self) -> None:
        """Merge all visible is disabled with one plain visible layer, and enabled with two."""
        action = self.menu.get_action_for_method(self.menu.merge_all_visible)
        self._refresh()
        self.assertFalse(action.isEnabled())
        self.image_stack.create_layer('top', layer_parent=self.image_stack.layer_stack, layer_index=0)
        self._refresh()
        self.assertTrue(action.isEnabled())

    def test_rename_without_panel_does_nothing(self) -> None:
        """Rename is a no-op until the layer panel exists."""
        self.menu.rename_layer()

    def test_rename_opens_layers_dock(self) -> None:
        """Rename opens the Layers dock and starts editing the active layer's name in its panel."""
        dock = self.window.dock(DockID.LAYERS)
        panel = LayerPanel(self.image_stack, Cache(), KeyConfig())
        dock.set_content(panel)
        dock.set_open(False)
        with patch.object(panel, 'start_rename') as start_rename:
            self.menu.rename_layer()
        start_rename.assert_called_once()
        self.assertFalse(dock.isHidden())
