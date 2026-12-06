"""Tests ImageViewer's context pin markers, its manual resolution label, the hatching over content outside the image,
its drop routing, and what deleting a viewer releases."""
import sys

from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QObject, QPoint, QPointF, QRect, QRectF, QSize, \
    Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication, QMainWindow
import shiboken6

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.canvas_extras import CanvasExtraCategory
from intrapaint.ui.graphics_items.context_pin_item import marker_size_for_view, DEFAULT_MARKER_SIZE, MIN_MARKER_SIZE, \
    MAX_MARKER_SIZE, MARKER_REFERENCE_VIEW_SIDE
from intrapaint.ui.image_viewer import ImageViewer, color_under_overlay, IMAGE_BORDER_COLOR, IMAGE_BORDER_OPACITY
from intrapaint.ui.ink_style import ink_colors
from intrapaint.util.generation_area_utils import RESOLUTION_RULE_MANUAL, RESOLUTION_RULE_MATCH_AREA
from test.base_test_case import IntraPaintTestCase
from test.ui.canvas_extras_helpers import hide_category

app = QApplication.instance() or QApplication(sys.argv)


class ImageViewerContextPinTest(IntraPaintTestCase):
    """Tests that viewers draw one marker per context pin."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                      self.undo_stack, self.app_config, self.cache)
        self.selection_layer = self.image_stack.selection_layer

    @staticmethod
    def _marker_count(viewer: ImageViewer) -> int:
        return len(viewer._context_pin_items)  # pylint: disable=protected-access

    def test_viewer_created_after_pins_draws_them(self) -> None:
        """A viewer created while pins exist, like a navigation panel opened later, draws markers for them."""
        self.image_stack.context_pins.set_points([QPoint(5, 5), QPoint(20, 40)])
        viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                             use_keybindings=False)
        self.assertEqual(self._marker_count(viewer), 2)

    def test_markers_follow_stored_generation_availability(self) -> None:
        """A viewer created while a generator is available shows its pin markers."""
        self.cache.set(Cache.IMAGE_GENERATION_AVAILABLE, True)
        self.image_stack.context_pins.set_points([QPoint(5, 5)])
        viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                             use_keybindings=False)
        self.assertEqual(self._marker_count(viewer), 1)
        # pylint: disable=protected-access
        self.assertTrue(all(item.isVisible() for item in viewer._context_pin_items))
        self.cache.set(Cache.IMAGE_GENERATION_AVAILABLE, False)
        self.assertFalse(any(item.isVisible() for item in viewer._context_pin_items))

    def test_markers_follow_pin_changes(self) -> None:
        """Markers are added and removed as pins change."""
        viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                             use_keybindings=False)
        self.assertEqual(self._marker_count(viewer), 0)
        self.image_stack.context_pins.add(QPoint(5, 5))
        self.assertEqual(self._marker_count(viewer), 1)
        self.image_stack.context_pins.clear()
        self.assertEqual(self._marker_count(viewer), 0)

    def test_marker_size_follows_view_size(self) -> None:
        """Resizing the view rescales existing markers, within the size limits."""
        self.image_stack.context_pins.set_points([QPoint(5, 5)])
        viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                             use_keybindings=False)
        viewer.resize(MARKER_REFERENCE_VIEW_SIDE * 2, MARKER_REFERENCE_VIEW_SIDE)
        viewer.resizeEvent(None)
        self.assertEqual(viewer.context_pin_marker_size, DEFAULT_MARKER_SIZE)
        viewer.resize(100, 100)
        viewer.resizeEvent(None)
        self.assertEqual(viewer.context_pin_marker_size, MIN_MARKER_SIZE)
        self.assertEqual(viewer._context_pin_items[0].marker_size, MIN_MARKER_SIZE)  # pylint: disable=protected-access


class ImageViewerManualResolutionLabelTest(IntraPaintTestCase):
    """Tests that the generation area carries a resolution label while the resolution rule is Manual."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MATCH_AREA)
        self.image_stack = ImageStack(QSize(512, 512), QSize(256, 256), QSize(8, 8), QSize(512, 512),
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.create_layer('Background')
        self.image_stack.generation_area = QRect(128, 128, 256, 256)
        self.viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                                  use_keybindings=False)
        self.viewer.resize(600, 600)
        self.viewer.resizeEvent(None)
        self.viewer.set_generation_area_visible(True)
        self.label = self.viewer.manual_resolution_label

    def test_label_shows_only_under_manual_rule(self) -> None:
        """The label shows the resolution under the Manual rule, follows resolution changes, and hides otherwise."""
        cache = self.cache
        self.assertFalse(self.label.isVisible())
        cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MANUAL)
        cache.set(Cache.GENERATION_SIZE, QSize(768, 512))
        self.assertTrue(self.label.isVisible())
        self.assertEqual(self.label.text, 'Manual resolution: 768 x 512')
        cache.set(Cache.GENERATION_SIZE, QSize(640, 448))
        self.assertEqual(self.label.text, 'Manual resolution: 640 x 448')
        cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MATCH_AREA)
        self.assertFalse(self.label.isVisible())

    def test_viewer_built_under_manual_rule_shows_stored_resolution(self) -> None:
        """A viewer built while the Manual rule and a resolution are stored labels the area with that resolution."""
        self.cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MANUAL)
        self.cache.set(Cache.GENERATION_SIZE, QSize(768, 512))
        viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                             use_keybindings=False)
        viewer.resize(600, 600)
        viewer.set_generation_area_visible(True)
        self.assertTrue(viewer.manual_resolution_label.isVisible())
        self.assertEqual(viewer.manual_resolution_label.text, 'Manual resolution: 768 x 512')

    def test_label_follows_its_setting(self) -> None:
        """Turning the label's setting off hides it under the Manual rule, and turning it back on shows it."""
        config = self.app_config
        self.cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MANUAL)
        config.set(AppConfig.SHOW_MANUAL_RESOLUTION_LABEL, False)
        self.assertFalse(self.label.isVisible())
        config.set(AppConfig.SHOW_MANUAL_RESOLUTION_LABEL, True)
        self.assertTrue(self.label.isVisible())

    def test_label_hides_with_generation_area(self) -> None:
        """Hiding the generation area outline hides the label with it."""
        self.cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MANUAL)
        self.viewer.set_generation_area_visible(False)
        self.assertFalse(self.label.isVisible())
        self.viewer.set_generation_area_visible(True)
        self.assertTrue(self.label.isVisible())

    def test_label_follows_area_and_moves_inside_when_zoomed(self) -> None:
        """The label anchors to the area's top left, above the edge until zooming to the area leaves no room there."""
        self.cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MANUAL)
        self.assertEqual(self.label.pos(), QPointF(128, 128))
        self.assertFalse(self.label.inside)
        self.image_stack.generation_area = QRect(64, 96, 256, 256)
        self.assertEqual(self.label.pos(), QPointF(64, 96))
        self.viewer.follow_generation_area = True
        self.assertTrue(self.label.inside)
        self.viewer.follow_generation_area = False
        self.viewer.reset_scale()
        self.assertFalse(self.label.inside)


class ImageViewerSurroundTest(IntraPaintTestCase):
    """Tests that the area around the image takes the theme's canvas surround color."""

    def test_background_fills_with_canvas_surround(self) -> None:
        """Drawing the background fills the exposed area with the canvas surround color, before the image's tiles."""
        image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                 self.undo_stack, self.app_config, self.cache)
        viewer = ImageViewer(None, image_stack, self.hotkey_filter, self.app_config, self.cache, use_keybindings=False)
        image = QImage(QSize(32, 32), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        viewer.drawBackground(painter, QRectF(0, 0, 32, 32))
        painter.end()
        surround = ink_colors().canvas_surround
        self.assertEqual(color_under_overlay(surround, QColor(IMAGE_BORDER_COLOR), IMAGE_BORDER_OPACITY).name(),
                         image.pixelColor(0, 0).name())

    def test_background_plain_surround_while_veil_hidden(self) -> None:
        """While canvas extras hide the image border veil, the background fills with the plain canvas surround."""
        image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                 self.undo_stack, self.app_config, self.cache)
        viewer = ImageViewer(None, image_stack, self.hotkey_filter, self.app_config, self.cache, use_keybindings=False)
        hide_category(viewer.canvas_extras, viewer, CanvasExtraCategory.CANVAS)
        image = QImage(QSize(32, 32), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        viewer.drawBackground(painter, QRectF(0, 0, 32, 32))
        painter.end()
        self.assertEqual(ink_colors().canvas_surround.name(), image.pixelColor(0, 0).name())

    def test_tiles_stay_inside_image(self) -> None:
        """The transparency tiles cover the image and stop at its edge, so none show around it while the image
        outline is hidden."""
        image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                 self.undo_stack, self.app_config, self.cache)
        viewer = ImageViewer(None, image_stack, self.hotkey_filter, self.app_config, self.cache, use_keybindings=False)
        viewer.resize(128, 128)
        viewer.show()
        viewer.reset_scale()
        hide_category(viewer.canvas_extras, viewer, CanvasExtraCategory.CANVAS)
        viewport = viewer.viewport()
        assert viewport is not None
        image = QImage(viewport.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        viewer.drawBackground(painter, QRectF(image.rect()))
        painter.end()
        # The view pixels the image covers run from its top left corner up to, but not including, its bottom right:
        top_left = viewer.mapFromScene(QPointF(0, 0))
        bottom_right = viewer.mapFromScene(QPointF(64, 64))
        surround = ink_colors().canvas_surround.name()
        middle_x = (top_left.x() + bottom_right.x()) // 2
        middle_y = (top_left.y() + bottom_right.y()) // 2
        outside = [(top_left.x() - 1, middle_y), (bottom_right.x(), middle_y),
                   (middle_x, top_left.y() - 1), (middle_x, bottom_right.y())]
        for x, y in outside:
            with self.subTest(outside=(x, y)):
                self.assertEqual(surround, image.pixelColor(x, y).name())
        inside = [(top_left.x(), middle_y), (bottom_right.x() - 1, middle_y),
                  (middle_x, top_left.y()), (middle_x, bottom_right.y() - 1)]
        for x, y in inside:
            with self.subTest(inside=(x, y)):
                self.assertNotEqual(surround, image.pixelColor(x, y).name())

    def test_surround_shows_through_image_border_veil(self) -> None:
        """Drawing the image border veil over the filled background gives the theme's surround color."""
        surround = ink_colors().canvas_surround
        under = color_under_overlay(surround, QColor(IMAGE_BORDER_COLOR), IMAGE_BORDER_OPACITY)
        shown = QImage(QSize(1, 1), QImage.Format.Format_ARGB32_Premultiplied)
        shown.fill(under)
        painter = QPainter(shown)
        painter.setOpacity(IMAGE_BORDER_OPACITY)
        painter.fillRect(0, 0, 1, 1, QColor(IMAGE_BORDER_COLOR))
        painter.end()
        for channel in ('red', 'green', 'blue'):
            self.assertAlmostEqual(getattr(surround, channel)(), getattr(shown.pixelColor(0, 0), channel)(), delta=1)

    def test_color_under_overlay(self) -> None:
        """The overlay math inverts compositing, and clamps colors the overlay can't produce."""
        self.assertEqual('#3c3d41', color_under_overlay(QColor('#303134'), QColor('black'), 0.2).name())
        self.assertEqual('#303134', color_under_overlay(QColor('#303134'), QColor('black'), 0.0).name())
        self.assertEqual('#303134', color_under_overlay(QColor('#303134'), QColor('black'), 1.0).name())
        self.assertEqual('#000000', color_under_overlay(QColor('#000000'), QColor('#808080'), 0.5).name())
        self.assertEqual('#ffffff', color_under_overlay(QColor('#ffffff'), QColor('#808080'), 0.5).name())


class ImageViewerLifetimeTest(IntraPaintTestCase):
    """Tests that deleting a viewer releases its scene and its layers' connections, while the image stack lives on."""

    def test_delete_releases_scene_and_layer_items(self) -> None:
        """Deleting a viewer deletes its scene and disconnects its layer items, so layer changes don't reach them."""
        image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                 self.undo_stack, self.app_config, self.cache)
        layer = image_stack.create_layer()
        viewer = ImageViewer(None, image_stack, self.hotkey_filter, self.app_config, self.cache, use_keybindings=False)
        scene = viewer.scene()
        layer_items = list(viewer._layer_items.values())  # pylint: disable=protected-access
        self.assertNotEqual(layer_items, [])
        viewer.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(shiboken6.isValid(scene))
        for layer_item in layer_items:
            self.assertEqual(layer_item._connections, [])  # pylint: disable=protected-access
        image = QImage(layer.size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0xff00ff00)
        layer.image = image


class ImageViewerOutsideHatchingTest(IntraPaintTestCase):
    """Tests that layer content outside the image is hatched, and content inside it isn't."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                      self.undo_stack, self.app_config, self.cache)
        self.layer = self.image_stack.create_layer('Layer')
        self.viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                                  use_keybindings=False)
        self.hatching = self.viewer.outside_hatching

    def _move_layer(self, transform: QTransform) -> None:
        self.layer.transform = transform
        self.image_stack.flush_render()

    def _fill_layer(self, color: QColor) -> None:
        image = QImage(self.layer.size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(color)
        self.layer.image = image
        self.image_stack.flush_render()

    def _render_scene(self) -> QImage:
        """Renders the scene at 1:1 over the image and the 32 pixels to its right."""
        scene = self.viewer.scene()
        assert scene is not None
        image = QImage(QSize(96, 64), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        scene.render(painter, QRectF(0, 0, 96, 64), QRectF(0, 0, 96, 64))
        painter.end()
        return image

    def test_no_hatching_inside_the_image(self) -> None:
        """A layer that fills the image leaves nothing to hatch."""
        self.assertTrue(self.hatching.region.isEmpty())

    def test_hatches_the_outside_part_of_a_layer(self) -> None:
        """A layer moved past the right edge is hatched over exactly the part outside the image."""
        self._move_layer(QTransform.fromTranslate(32, 0))
        self.assertEqual(self.hatching.region.boundingRect(), QRectF(64, 0, 32, 64))
        self.assertTrue(self.hatching.region.contains(QPointF(80, 32)))
        self.assertFalse(self.hatching.region.contains(QPointF(48, 32)))

    def test_follows_moves_rotation_and_visibility(self) -> None:
        """The hatching follows the layer back inside, its rotated outline, and hiding the layer."""
        self._move_layer(QTransform.fromTranslate(32, 0))
        self._move_layer(QTransform())
        self.assertTrue(self.hatching.region.isEmpty())
        self.layer.rotate(45)
        self.image_stack.flush_render()
        region = self.hatching.region
        self.assertFalse(region.isEmpty())
        # The rotated square's corners stick out past the middle of each edge, but not at the image corners:
        self.assertTrue(region.contains(QPointF(32, -4)))
        self.assertTrue(region.contains(QPointF(68, 32)))
        self.assertFalse(region.contains(QPointF(-1, -1)))
        self.layer.visible = False
        self.image_stack.flush_render()
        self.assertTrue(self.hatching.region.isEmpty())

    def test_hatching_contrasts_with_any_layer_color(self) -> None:
        """Outside the image, black and white layers each show both their own color and a contrasting one, and
        pixels inside the image are unchanged."""
        self._move_layer(QTransform.fromTranslate(32, 0))
        for color in (QColor(Qt.GlobalColor.black), QColor(Qt.GlobalColor.white)):
            self._fill_layer(color)
            hatched = self._render_scene()
            self.hatching.setVisible(False)
            plain = self._render_scene()
            self.hatching.setVisible(True)
            # The image outline draws just past the edge, so sample clear of it:
            outside = [hatched.pixelColor(x, y).lightness() for x in range(76, 96) for y in range(10, 54)]
            differences = [abs(value - color.lightness()) for value in outside]
            self.assertLess(min(differences), 60, color.name())
            self.assertGreater(max(differences), 100, color.name())
            for x, y in ((10, 10), (40, 50), (63, 0)):
                self.assertEqual(plain.pixelColor(x, y), hatched.pixelColor(x, y), (color.name(), x, y))

    def test_hidden_with_canvas_extras(self) -> None:
        """Hiding the canvas category hides the hatching."""
        self._move_layer(QTransform.fromTranslate(32, 0))
        self.assertTrue(self.hatching.isVisible())
        hide_category(self.viewer.canvas_extras, self.viewer, CanvasExtraCategory.CANVAS)
        self.assertFalse(self.hatching.isVisible())
        self.viewer.canvas_extras.hide_mode = False
        self.assertTrue(self.hatching.isVisible())

    def test_cleared_when_the_last_layer_is_removed(self) -> None:
        """With no layers left there is nothing to hatch."""
        self._move_layer(QTransform.fromTranslate(32, 0))
        self.image_stack.remove_layer(self.layer)
        self.image_stack.flush_render()
        self.assertTrue(self.hatching.region.isEmpty())


class MarkerSizeForViewTest(IntraPaintTestCase):
    """Tests marker_size_for_view's scaling and limits."""

    def test_scales_with_shorter_side(self) -> None:
        """The marker size scales with the view's shorter side."""
        self.assertEqual(marker_size_for_view(QSize(3000, MARKER_REFERENCE_VIEW_SIDE)), DEFAULT_MARKER_SIZE)
        self.assertEqual(marker_size_for_view(QSize(MARKER_REFERENCE_VIEW_SIDE * 3 // 2, 3000)),
                         DEFAULT_MARKER_SIZE * 3 // 2)

    def test_clamped(self) -> None:
        """Tiny and huge views stay within the marker size limits."""
        self.assertEqual(marker_size_for_view(QSize(10, 10)), MIN_MARKER_SIZE)
        self.assertEqual(marker_size_for_view(QSize(10000, 10000)), MAX_MARKER_SIZE)


DOCK_DRAG_MIME = 'application/x-qt-mainwindowdrag-window'
CLAIMED_DRAG_MIME = 'application/x-intrapaint-test-drop'


class _DragWatcher(QObject):
    """Installed on a top-level window to record whether a DragEnter reached it."""

    def __init__(self, window: QMainWindow) -> None:
        super().__init__(window)
        self.window_saw_drag = False

    def eventFilter(self, _watched: QObject, event: QEvent) -> bool:  # pylint: disable=invalid-name
        """Records a DragEnter, and lets Qt's own drag handling run."""
        if event.type() == QEvent.Type.DragEnter:
            self.window_saw_drag = True
        return False


class _DropClaimingViewer(ImageViewer):
    """An image viewer that claims one sample drag format, as the canvas drop feature will."""

    def accepts_mime_data(self, mime_data: QMimeData) -> bool:
        """Returns whether the drag carries the claimed sample format."""
        return mime_data is not None and mime_data.hasFormat(CLAIMED_DRAG_MIME)


class ImageViewerDropRoutingTest(IntraPaintTestCase):
    """Tests that an image view claims only the drags it handles, passing Qt's dock drag up to
    the main window instead of letting its scene swallow it."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(QSize(64, 64), QSize(64, 64), QSize(8, 8), QSize(64, 64),
                                      self.undo_stack, self.app_config, self.cache)
        self.viewer = ImageViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                                  use_keybindings=False)
        self.window = QMainWindow()
        self.window.setCentralWidget(self.viewer)
        self.window.resize(300, 200)
        self.window.show()
        self.watcher = _DragWatcher(self.window)
        self.window.installEventFilter(self.watcher)

    def tearDown(self) -> None:
        self.window.hide()
        super().tearDown()

    @classmethod
    def _drag_enter(cls, viewer: ImageViewer, mime: QMimeData, action: Qt.DropAction) -> QDragEnterEvent:
        """Sends a DragEnter for `mime` to `viewer`'s viewport, as a drag over the canvas."""
        event = QDragEnterEvent(QPoint(50, 50), action, mime, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(viewer.viewport(), event)
        return event

    def test_dock_drag_passes_up_over_the_view(self) -> None:
        """A drag a view doesn't claim, like Qt's Wayland dock drag, is ignored at the viewport
        and reaches the window above the view, so a dock can drop over the canvas."""
        mime = QMimeData()
        mime.setData(DOCK_DRAG_MIME, b'')
        event = self._drag_enter(self.viewer, mime, Qt.DropAction.MoveAction)
        self.assertFalse(event.isAccepted())
        self.assertTrue(self.watcher.window_saw_drag)

    def test_claimed_drag_is_accepted_by_the_view(self) -> None:
        """A drag that `accepts_mime_data` claims is accepted at the view, which stops the
        drag's parent walk before it reaches the window."""
        claiming = _DropClaimingViewer(None, self.image_stack, self.hotkey_filter, self.app_config, self.cache,
                                       use_keybindings=False)
        window = QMainWindow()
        window.setCentralWidget(claiming)
        window.resize(300, 200)
        window.show()
        watcher = _DragWatcher(window)
        window.installEventFilter(watcher)
        mime = QMimeData()
        mime.setData(CLAIMED_DRAG_MIME, b'')
        event = self._drag_enter(claiming, mime, Qt.DropAction.CopyAction)
        self.assertTrue(event.isAccepted())
        self.assertEqual(event.dropAction(), Qt.DropAction.CopyAction)
        self.assertFalse(watcher.window_saw_drag)

    def test_accepts_mime_data_is_false_by_default(self) -> None:
        """The base view claims no drag formats, so every drag passes up the widget chain."""
        self.assertFalse(self.viewer.accepts_mime_data(QMimeData()))
