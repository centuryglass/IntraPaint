"""Tests that the image, layer, color and MyPaint brush panels show the stored config values they are built from."""
import os

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.panel.color_panel import ColorControlPanel, TAB_KEYS
from intrapaint.ui.panel.image_panel import ImagePanel
from intrapaint.ui.panel.layer_ui.layer_panel import LayerPanel
from intrapaint.ui.panel.layer_ui.layer_row import LARGE_THUMBNAIL_SIZE
from intrapaint.ui.panel.mypaint_brush_panel import BRUSH_DIR, FAV_CONFIG_KEY, FAVORITES_CATEGORY_NAME, \
    MypaintBrushPanel
from intrapaint.undo_stack import UndoStack
from intrapaint.util.visual.key_hint_text import key_hint_text
from test.base_test_case import IntraPaintTestCase

GENERATION_AREA_COLOR = '#ff123456'
STORED_BINDING = 'Ctrl+K'


def _image_stack(undo_stack: UndoStack, app_config: AppConfig, cache: Cache) -> ImageStack:
    return ImageStack(QSize(512, 384), QSize(256, 256), QSize(8, 8), QSize(2048, 2048),
                      undo_stack, app_config, cache)


class UiPanelConfigTest(IntraPaintTestCase):
    """Builds each panel after setting non-default values, and checks it shows them.

    These pin what a panel reads while it is built, so a panel wired to the wrong config shows the wrong values.
    """

    def test_image_panel_rulers_hidden(self) -> None:
        """With rulers turned off, the panel builds its rulers hidden."""
        self.app_config.set(AppConfig.SHOW_RULERS, False)
        panel = ImagePanel(_image_stack(self.undo_stack, self.app_config, self.cache), self.hotkey_filter,
                           self.app_config, self.cache, self.key_config, include_rulers=True)
        for ruler in panel.rulers:
            assert ruler is not None
            self.assertTrue(ruler.isHidden())

    def test_image_panel_highlights(self) -> None:
        """With generation available, the rulers start out highlighting the generation area in the stored color."""
        self.cache.set(Cache.IMAGE_GENERATION_AVAILABLE, True)
        self.app_config.set(AppConfig.RULER_GENERATION_AREA_COLOR, GENERATION_AREA_COLOR)
        panel = ImagePanel(_image_stack(self.undo_stack, self.app_config, self.cache), self.hotkey_filter,
                           self.app_config, self.cache, self.key_config, include_rulers=True)
        self.assertTrue(panel.image_generation_controls_visible)
        horizontal, vertical = panel.rulers
        assert horizontal is not None and vertical is not None
        for ruler in (horizontal, vertical):
            self.assertEqual([highlight.color for highlight in ruler.highlights], [QColor(GENERATION_AREA_COLOR)])

    def test_image_panel_highlights_off(self) -> None:
        """With ruler highlights turned off, the rulers start out with none."""
        self.cache.set(Cache.IMAGE_GENERATION_AVAILABLE, True)
        self.app_config.set(AppConfig.SHOW_RULER_HIGHLIGHTS, False)
        panel = ImagePanel(_image_stack(self.undo_stack, self.app_config, self.cache), self.hotkey_filter,
                           self.app_config, self.cache, self.key_config, include_rulers=True)
        for ruler in panel.rulers:
            assert ruler is not None
            self.assertEqual(ruler.highlights, [])

    def test_layer_panel(self) -> None:
        """The layer panel takes the stored thumbnail size, and its More buttons name the stored bindings."""
        self.cache.set(Cache.LAYER_THUMBNAIL_SIZE, 'Large')
        self.key_config.set(KeyConfig.SELECT_NEXT_LAYER_SHORTCUT, [STORED_BINDING])
        panel = LayerPanel(_image_stack(self.undo_stack, self.app_config, self.cache), self.cache, self.key_config)
        self.assertEqual(panel.layer_list.thumbnail_size, LARGE_THUMBNAIL_SIZE)
        # pylint: disable=protected-access
        self.assertEqual(panel._thumbnail_size_box.currentData(), 'Large')
        self.assertTrue(panel._select_next_button.text().endswith(f'({key_hint_text([STORED_BINDING])})'))

    def test_color_panel_tab(self) -> None:
        """The standalone color panel opens on the stored tab."""
        self.cache.set(Cache.COLOR_PANEL_TAB, TAB_KEYS[2])
        panel = ColorControlPanel(self.app_config, self.cache, self.key_config, standalone=True)
        tab_bar = panel.tab_bar
        assert tab_bar is not None
        self.assertEqual(tab_bar.currentIndex(), 2)

    def test_mypaint_brush_panel_favorites(self) -> None:
        """The brush picker's Favorites category holds the stored favorites."""
        self.app_config.set(FAV_CONFIG_KEY, ['classic/charcoal'])
        panel = MypaintBrushPanel(self.app_config, self.cache, Cache.MYPAINT_BRUSH)
        panel.set_category(FAVORITES_CATEGORY_NAME)
        self.assertEqual([os.path.abspath(path) for path in panel.grid.brush_paths()],
                         [os.path.abspath(os.path.join(BRUSH_DIR, 'classic', 'charcoal.myb'))])
