"""Tests the layer transform tool through mouse input on the canvas and edits in its control panel."""
import math
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QTransform, Qt
from PySide6.QtWidgets import QMenu

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.tools.layer_transform_state import MAX_SKEW
from intrapaint.tools.layer_transform_tool import LayerTransformTool
from intrapaint.ui.graphics_items.layer_graphics_item import LayerGraphicsItem
from intrapaint.ui.graphics_items.transform_outline import (TransformOutline, ORIGIN_HANDLE_ID, BR_HANDLE_ID,
                                                     TRANSFORM_MODE_ROTATE, TL_HANDLE_ID, TOP_HANDLE_ID,
                                                     RIGHT_HANDLE_ID, BOTTOM_HANDLE_ID)
from intrapaint.ui.input_fields.geometry_block import ANGLE, HEIGHT, SCALE_X, SKEW, WIDTH, X, Y
from intrapaint.ui.panel.tool_control_panels.layer_transform_tool_panel import LayerTransformToolPanel
from intrapaint.util.visual.geometry_utils import extract_transform_parameters
from intrapaint.util.visual.image_utils import create_transparent_image
from test.render_assertions import full_render
from test.tools.tool_test_case import ToolTestCase

LAYER_WIDTH = 200
LAYER_HEIGHT = 100
LAYER_OFFSET = QPoint(100, 150)

# Tolerance in pixels for positions computed through matrix decomposition:
POSITION_TOLERANCE = 0.01


class LayerTransformToolTest(ToolTestCase):
    """Tests the transform tool's canvas outline, control panel and layer transform staying in agreement."""

    def setUp(self) -> None:
        super().setUp()
        image = QImage(LAYER_WIDTH, LAYER_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.red)
        self.layer = self.image_stack.create_layer(image_data=image, transform=QTransform.fromTranslate(
            LAYER_OFFSET.x(), LAYER_OFFSET.y()))
        self.image_stack.active_layer = self.layer
        self.tool = LayerTransformTool(self.image_stack, self.image_viewer, self.cache, self.key_config)
        self.tool_controller.add_tool(self.tool)
        self.activate_tool(self.tool)
        self.outline: TransformOutline = self.tool._transform_outline
        self.panel: LayerTransformToolPanel = self.tool._control_panel
        self.undo_stack.clear()

    def _scene_point_of(self, layer_point: QPointF) -> QPointF:
        """Maps a point in the layer's untransformed coordinates through the layer's current transform."""
        return self.layer.transform.map(layer_point)

    def _scene_corners(self) -> list[QPointF]:
        return [self._scene_point_of(QPointF(x, y)) for x, y in ((0, 0), (LAYER_WIDTH, 0), (0, LAYER_HEIGHT),
                                                                 (LAYER_WIDTH, LAYER_HEIGHT))]

    def assert_points_equal(self, actual: QPointF, expected: QPointF, msg: str = '') -> None:
        """Asserts that two points are within POSITION_TOLERANCE of each other on both axes."""
        self.assertAlmostEqual(actual.x(), expected.x(), delta=POSITION_TOLERANCE, msg=f'{msg} x: {actual} {expected}')
        self.assertAlmostEqual(actual.y(), expected.y(), delta=POSITION_TOLERANCE, msg=f'{msg} y: {actual} {expected}')

    def assert_panel_matches_state(self) -> None:
        """Asserts that every panel field shows the tool state's current value."""
        origin = self.tool.state.origin_pos
        self.assertAlmostEqual(self.panel.x_position, origin.x(), places=2)
        self.assertAlmostEqual(self.panel.y_position, origin.y(), places=2)
        self.assertAlmostEqual(self.panel.layer_width, self.tool.state.width, places=2)
        self.assertAlmostEqual(self.panel.layer_height, self.tool.state.height, places=2)
        x_scale, y_scale = self.tool.state.x_scale, self.tool.state.y_scale
        self.assertAlmostEqual(self.panel.x_scale, x_scale, places=2)
        self.assertAlmostEqual(self.panel.y_scale, y_scale, places=2)
        self.assertAlmostEqual(self.panel.rotation, self.tool.state.rotation, places=2)
        self.assertAlmostEqual(self.panel.skew, self.tool.state.skew, places=2)

    def _handle_image_point(self, handle_id: str) -> QPoint:
        handle = self.outline._handles[handle_id]
        scene_point = handle.mapToScene(handle.rect().center())
        return QPoint(int(scene_point.x()), int(scene_point.y()))

    def test_activate_loads_layer(self) -> None:
        """Activating the tool loads the active layer's transform into the outline and the panel."""
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assertEqual(self.outline.rect(), QRectF(0, 0, LAYER_WIDTH, LAYER_HEIGHT))
        self.assertEqual(self.panel.x_position, LAYER_OFFSET.x() + LAYER_WIDTH / 2)
        self.assertEqual(self.panel.y_position, LAYER_OFFSET.y() + LAYER_HEIGHT / 2)
        self.assertEqual(self.panel.layer_width, LAYER_WIDTH)
        self.assertEqual(self.panel.layer_height, LAYER_HEIGHT)
        self.assertEqual(self.panel.x_scale, 1.0)
        self.assertEqual(self.panel.y_scale, 1.0)
        self.assertEqual(self.panel.rotation, 0.0)

    def test_drag_moves_layer(self) -> None:
        """Dragging inside the layer moves it by the drag distance and updates the panel."""
        start = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        self.mouse_drag([start, start + QPoint(10, 5), start + QPoint(30, 40)])
        self.assert_points_equal(self._scene_point_of(QPointF()), QPointF(LAYER_OFFSET + QPoint(30, 40)))
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assert_panel_matches_state()

    def test_drag_undo(self) -> None:
        """Undoing a drag merged into one undo entry restores the layer's original position."""
        original = self.layer.transform
        start = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        self.mouse_drag([start, start + QPoint(10, 5), start + QPoint(30, 40)])
        self.assertNotEqual(self.layer.transform, original)
        self.undo_stack.undo()
        self.assertEqual(self.layer.transform, original)
        self.assertEqual(self.outline.transform(), original)
        self.assert_panel_matches_state()

    def test_drag_previews_without_changing_layer(self) -> None:
        """While the button is held, a preview item moves and the layer's transform stays as it was."""
        original = self.layer.transform
        start = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        self.mouse_press(start)
        self.mouse_move(start + QPoint(10, 5))
        self.mouse_move(start + QPoint(30, 40))
        self.assertEqual(self.layer.transform, original)
        self.assertFalse(self.layer.visible)
        preview = self.tool._drag_preview
        self.assertIsNotNone(preview)
        self.assertEqual(preview.transform(), self.outline.transform())
        self.assert_panel_matches_state()
        self.mouse_release(start + QPoint(30, 40))
        self.assertIsNone(self.tool._drag_preview)
        self.assertTrue(self.layer.visible)

    def test_drag_result_matches_direct_transform(self) -> None:
        """A drag leaves the same composite and undo history as setting the final transform directly."""
        start = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        self.mouse_drag([start, start + QPoint(10, 5), start + QPoint(30, 40)])
        self.image_stack.flush_render()
        dragged = full_render(self.image_stack)
        dragged_transform = self.layer.transform
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.layer.transform = dragged_transform
        self.image_stack.flush_render()
        self.assertEqual(full_render(self.image_stack), dragged)

    def test_canceled_drag_leaves_composite_unchanged(self) -> None:
        """Deselecting the layer mid-drag discards the preview and restores the layer and composite."""
        self.image_stack.flush_render()
        before = full_render(self.image_stack)
        original = self.layer.transform
        start = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        self.mouse_press(start)
        self.mouse_move(start + QPoint(30, 40))
        self.assertIsNotNone(self.tool._drag_preview)
        self.tool.set_layer(None)
        self.assertIsNone(self.tool._drag_preview)
        self.assertTrue(self.layer.visible)
        self.assertEqual(self.layer.transform, original)
        self.image_stack.flush_render()
        self.assertEqual(full_render(self.image_stack), before)

    def _add_cover(self, rect: QRect, color: QColor | Qt.GlobalColor = Qt.GlobalColor.blue,
                   parent: LayerGroup | None = None) -> ImageLayer:
        """Adds a filled layer at the top of a group, or of the whole image, keeping the dragged layer active."""
        image = QImage(rect.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(color)
        cover = self.image_stack.create_layer(image_data=image, layer_index=0,
                                              layer_parent=parent or self.image_stack.layer_stack,
                                              transform=QTransform.fromTranslate(rect.x(), rect.y()))
        self.image_stack.active_layer = self.layer
        return cover

    def _add_top_group(self) -> LayerGroup:
        return self.image_stack.create_layer_group(layer_parent=self.image_stack.layer_stack, layer_index=0)

    def _start_drag(self, offset: QPoint) -> None:
        """Drags the layer by offset and leaves the button held."""
        start = LAYER_OFFSET + QPoint(20, 20)
        self.mouse_press(start)
        self.mouse_move(start + QPoint(10, 5))
        self.mouse_move(start + offset)
        self.assertIsNotNone(self.tool._drag_preview)

    def _drag_view(self, scale: float = 1.0, pixel_ratio: float = 1.0) -> QImage:
        """Returns the canvas as the view shows it mid-drag, without the background or any marker.

        Markers are made transparent, since hiding the outline would release its mouse grab and strand the drag."""
        self.image_stack.flush_render()
        scene = self.image_viewer.scene()
        marker_opacities = [(item, item.opacity()) for item in scene.items()
                            if item is not self.tool._drag_preview and not isinstance(item, LayerGraphicsItem)]
        for item, _ in marker_opacities:
            item.setOpacity(0.0)
        size = self.IMAGE_SIZE * scale
        image = create_transparent_image(size * pixel_ratio)
        image.setDevicePixelRatio(pixel_ratio)
        painter = QPainter(image)
        scene.render(painter, QRectF(QPointF(), size.toSizeF()), QRectF(QPointF(), self.IMAGE_SIZE.toSizeF()))
        painter.end()
        for item, opacity in marker_opacities:
            item.setOpacity(opacity)
        image.setDevicePixelRatio(1.0)
        return image

    def _assert_view_matches_release(self, offset: QPoint) -> None:
        """Asserts that a held drag shows the same image as the composite after its release."""
        shown = self._drag_view()
        self.mouse_release(LAYER_OFFSET + QPoint(20, 20) + offset)
        self.image_stack.flush_render()
        self.assertEqual(shown, full_render(self.image_stack))

    def test_drag_stays_under_opaque_layer(self) -> None:
        """During a drag, an opaque layer above stays on top, and the cover stays in place as the layer moves."""
        self._add_cover(QRect(200, 100, 60, 300))
        offset = QPoint(30, 40)
        self._start_drag(offset)
        view = self._drag_view()
        self.assertEqual(view.pixelColor(230, 240), QColor(Qt.GlobalColor.blue))
        self.assertEqual(view.pixelColor(190, 240), QColor(Qt.GlobalColor.red))
        self.assertEqual(view.pixelColor(270, 240), QColor(Qt.GlobalColor.red))
        self._assert_view_matches_release(offset)

    def test_drag_stays_under_grouped_and_transformed_layers(self) -> None:
        """Cover applies from groups above, from transformed layers and from above the dragged layer's own group."""
        group = self._add_top_group()
        self.image_stack.move_layer(self.layer, group, 0)
        self._add_cover(QRect(150, 180, 30, 30), parent=group)
        upper_group = self._add_top_group()
        self.assertEqual(self.image_stack.layer_stack.child_layers, [upper_group, group])
        scaled = self._add_cover(QRect(0, 0, 20, 20), Qt.GlobalColor.green, upper_group)
        scaled.transform = QTransform.fromScale(3, 2) * QTransform.fromTranslate(220, 200)
        self._add_cover(QRect(190, 180, 20, 90)).visible = False
        offset = QPoint(30, 40)
        self._start_drag(offset)
        self._assert_view_matches_release(offset)

    def test_drag_under_partly_transparent_layer(self) -> None:
        """A half transparent layer above lets half of the preview through."""
        self._add_cover(QRect(200, 100, 60, 300), QColor(0, 0, 255, 128))
        backdrop = QImage(self.IMAGE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        backdrop.fill(Qt.GlobalColor.white)
        self.image_stack.create_layer(image_data=backdrop, layer_parent=self.image_stack.layer_stack, layer_index=2)
        self.image_stack.active_layer = self.layer
        self._start_drag(QPoint(30, 40))
        view = self._drag_view()
        self.assertEqual(view.pixelColor(190, 240), QColor(Qt.GlobalColor.red))
        # Half red over the composite of half blue on white, (127, 127, 255):
        covered = view.pixelColor(230, 240)
        self.assertAlmostEqual(covered.red(), 191, delta=2)
        self.assertAlmostEqual(covered.green(), 64, delta=2)
        self.assertAlmostEqual(covered.blue(), 128, delta=2)

    def test_drag_under_blended_layer_stays_visible(self) -> None:
        """An opaque Multiply layer above doesn't hide the dragged layer."""
        self._add_cover(QRect(QPoint(), self.IMAGE_SIZE)).composition_mode = CompositeMode.MULTIPLY
        self._start_drag(QPoint(30, 40))
        self.assertEqual(self._drag_view().pixelColor(230, 240), QColor(Qt.GlobalColor.red))

    def test_drag_cover_is_aligned_when_scaled(self) -> None:
        """The cover lines up with the layer above at other zoom levels and pixel ratios, and under a rotated layer."""
        self.layer.transform = QTransform().rotate(20) * QTransform.fromTranslate(LAYER_OFFSET.x(), LAYER_OFFSET.y())
        cover = QRect(200, 100, 60, 300)
        self._add_cover(cover)
        self._start_drag(QPoint(30, 40))
        for scale, pixel_ratio in ((2.0, 1.0), (1.0, 2.0), (1.0, 1.5), (0.5, 1.0)):
            with self.subTest(scale=scale, pixel_ratio=pixel_ratio):
                view = self._drag_view(scale, pixel_ratio)
                factor = scale * pixel_ratio
                row = int(260 * factor)
                left, right = int(cover.left() * factor), int((cover.right() + 1) * factor)
                for x in (left, right - 1):
                    self.assertEqual(view.pixelColor(x, row), QColor(Qt.GlobalColor.blue), x)
                for x in (left - 1, right):
                    self.assertEqual(view.pixelColor(x, row), QColor(Qt.GlobalColor.red), x)

    def test_drag_renders_cover_once(self) -> None:
        """Moving the mouse during a drag never renders the content above again."""
        cover = self._add_cover(QRect(200, 100, 60, 300))
        start = LAYER_OFFSET + QPoint(20, 20)
        with patch.object(cover, 'render', wraps=cover.render) as render:
            self.mouse_press(start)
            for step in range(1, 6):
                self.mouse_move(start + QPoint(10 * step, 5 * step))
            self.assertEqual(render.call_count, 1)

    def test_drag_preview_uses_group_opacity(self) -> None:
        """The preview is as faint as the layer is inside its translucent groups."""
        group = self._add_top_group()
        self.image_stack.move_layer(self.layer, group, 0)
        group.opacity = 0.5
        self.layer.opacity = 0.5
        self.image_stack.active_layer = self.layer
        self._start_drag(QPoint(30, 40))
        self.assertAlmostEqual(self.tool._drag_preview.opacity(), 0.25)

    def test_layer_in_hidden_group_has_no_preview(self) -> None:
        """Dragging a layer in a hidden group shows no preview, and still moves the layer."""
        group = self._add_top_group()
        self.image_stack.move_layer(self.layer, group, 0)
        self.image_stack.active_layer = self.layer
        group.visible = False
        original = self.layer.transform
        self.tool._drag_start_slot()
        self.tool._move_slot(30, 40)
        self.assertIsNone(self.tool._drag_preview)
        self.assertEqual(self.layer.transform, original * QTransform.fromTranslate(30, 40))
        self.tool._drag_finish_slot()

    def test_non_left_click_does_not_start_drag(self) -> None:
        """A middle or right click on the outline leaves no drag in progress, so activating another layer shows it
        normally instead of as a drag preview."""
        lower_image = QImage(LAYER_WIDTH * 2, LAYER_HEIGHT * 2, QImage.Format.Format_ARGB32_Premultiplied)
        lower_image.fill(Qt.GlobalColor.blue)
        lower_layer = self.image_stack.create_layer(image_data=lower_image, layer_index=1)
        self.image_stack.active_layer = self.layer
        click_point = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        for button in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            with self.subTest(button=button):
                self.mouse_press(click_point, button)
                self.mouse_release(click_point, button)
                self._close_layer_menu()
                self.image_stack.active_layer = lower_layer
                self.assertIsNone(self.tool._drag_preview)
                self.assertTrue(lower_layer.visible)
                self.tool.set_x(self.panel.x_position + 5)
                self.assertIsNone(self.tool._drag_preview)
                self.assertTrue(lower_layer.visible)
                self.image_stack.active_layer = self.layer

    def _close_layer_menu(self) -> None:
        """Closes the layer menu a right click opens, if any."""
        menu = self.tool._layer_menu
        if menu is not None:
            menu.close()

    def test_drag_is_one_undo_step(self) -> None:
        """One drag adds one undo entry."""
        start = QPoint(LAYER_OFFSET.x() + 20, LAYER_OFFSET.y() + 20)
        self.mouse_drag([start, start + QPoint(10, 5), start + QPoint(30, 40)])
        self.assertEqual(self.undo_stack.undo_count(), 1)

    def test_handle_drag_is_one_undo_step(self) -> None:
        """A corner handle drag adds one undo entry. An origin handle drag, which leaves the layer in place, adds none.
           Both are drags from press to release."""
        for handle_id, undo_count in ((BR_HANDLE_ID, 1), (ORIGIN_HANDLE_ID, 0)):
            with self.subTest(handle_id):
                self.undo_stack.clear()
                start = self._handle_image_point(handle_id)
                self.mouse_press(start)
                self.mouse_move(start + QPoint(10, 5))
                self.mouse_move(start + QPoint(30, 20))
                self.assertTrue(self.tool._mouse_dragging)
                self.mouse_release(start + QPoint(30, 20))
                self.assertFalse(self.tool._mouse_dragging)
                self.assertEqual(self.undo_stack.undo_count(), undo_count)

    def test_corner_drag_uses_preview(self) -> None:
        """While a corner handle is held, a preview item scales and the layer's transform stays as it was."""
        original = self.layer.transform
        start = self._handle_image_point(BR_HANDLE_ID)
        self.mouse_press(start)
        self.mouse_move(start + QPoint(50, 25))
        self.assertEqual(self.layer.transform, original)
        self.assertIsNotNone(self.tool._drag_preview)
        self.mouse_release(start + QPoint(50, 25))
        self.assertIsNone(self.tool._drag_preview)
        self.assertNotEqual(self.layer.transform, original)
        self.assertEqual(self.outline.transform(), self.layer.transform)

    def test_panel_field_drag_is_one_undo_step(self) -> None:
        """Scrub-dragging a panel field adds one undo entry, and undoing it restores the original transform."""
        original = self.layer.transform
        field = self.panel.geometry_block.field(X)
        field.dragStarted.emit()
        for x_pos in (10.0, 20.0, 30.0):
            field.set_value(x_pos)
        field.dragFinished.emit()
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.layer.transform, original)
        self.assert_panel_matches_state()

    def test_corner_drag_scales(self) -> None:
        """Dragging the bottom-right handle scales the layer and leaves the top-left corner fixed."""
        start = self._handle_image_point(BR_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(50, 25), start + QPoint(100, 50)])
        self.assert_points_equal(self._scene_point_of(QPointF()), QPointF(LAYER_OFFSET))
        self.assertAlmostEqual(self.tool.state.width, LAYER_WIDTH * 1.5, delta=1.0)
        self.assertAlmostEqual(self.tool.state.height, LAYER_HEIGHT * 1.5, delta=1.0)
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assert_panel_matches_state()

    def test_panel_position(self) -> None:
        """Setting X and Y in the panel puts the transformation origin there, and the fields read back what was set."""
        self.panel.geometry_block.field(X).set_value(40.0)
        self.panel.geometry_block.field(Y).set_value(60.0)
        self.assert_points_equal(self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2)), QPointF(40.0, 60.0))
        self.assertEqual(self.panel.x_position, 40.0)
        self.assertEqual(self.panel.y_position, 60.0)
        self.assert_panel_matches_state()

    def test_panel_position_stable_under_rotation_and_resize(self) -> None:
        """Rotating or resizing in the panel leaves X and Y unchanged."""
        before = (self.panel.x_position, self.panel.y_position)
        self.panel.geometry_block.field(ANGLE).set_value(45.0)
        self.panel.geometry_block.field(WIDTH).set_value(LAYER_WIDTH * 2.0)
        self.assertAlmostEqual(self.panel.x_position, before[0], places=2)
        self.assertAlmostEqual(self.panel.y_position, before[1], places=2)
        self.assert_panel_matches_state()

    def test_panel_size(self) -> None:
        """Setting width and height in the panel scales the layer to that size and updates the scale fields."""
        self.panel.geometry_block.field(WIDTH).set_value(LAYER_WIDTH * 2.0)
        self.panel.geometry_block.field(HEIGHT).set_value(LAYER_HEIGHT * 0.5)
        self.assertAlmostEqual(self.tool.state.width, LAYER_WIDTH * 2.0, places=2)
        self.assertAlmostEqual(self.tool.state.height, LAYER_HEIGHT * 0.5, places=2)
        self.assertAlmostEqual(self.panel.x_scale, 2.0, places=2)
        self.assertAlmostEqual(self.panel.y_scale, 0.5, places=2)
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assert_panel_matches_state()

    def test_panel_size_keeps_flip(self) -> None:
        """Typing a width or height for a flipped layer resizes it and leaves it flipped."""
        for label, flip, field_name, size in (('horizontal', self.layer.flip_horizontal, WIDTH, LAYER_WIDTH * 1.5),
                                              ('vertical', self.layer.flip_vertical, HEIGHT, LAYER_HEIGHT * 1.5)):
            with self.subTest(label):
                self.layer.set_transform(QTransform.fromTranslate(LAYER_OFFSET.x(), LAYER_OFFSET.y()))
                flip()
                self.panel.geometry_block.field(field_name).set_value(size)
                transform = self.layer.transform
                self.assertLess(transform.determinant(), 0.0)
                self.assertAlmostEqual(abs(transform.determinant()), 1.5, places=4)
                self.assert_panel_matches_state()

    def test_panel_scale_keeps_center(self) -> None:
        """Setting a scale in the panel scales about the transformation origin, which starts at the layer center."""
        center = self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2))
        self.panel.geometry_block.field(SCALE_X).set_value(2.0)
        self.assert_points_equal(self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2)), center)

    def test_panel_rotation_keeps_center(self) -> None:
        """Setting a rotation in the panel rotates about the transformation origin, which starts at the layer
           center."""
        center = self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2))
        self.panel.geometry_block.field(ANGLE).set_value(90.0)
        self.assertAlmostEqual(self.tool.state.rotation, 90.0, places=2)
        self.assert_points_equal(self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2)), center)
        self.assert_panel_matches_state()

    def test_panel_x_under_rotation(self) -> None:
        """With the layer rotated, setting X moves the origin to X without changing the rotation."""
        self.layer.transform = QTransform.fromTranslate(LAYER_OFFSET.x(), LAYER_OFFSET.y()).rotate(30.0)
        self.panel.geometry_block.field(X).set_value(50.0)
        origin = self.outline.transformation_origin
        self.assertAlmostEqual(self._scene_point_of(origin).x(), 50.0, delta=POSITION_TOLERANCE)
        self.assertAlmostEqual(self.panel.x_position, 50.0, places=2)
        self.assertAlmostEqual(self.tool.state.rotation, 30.0, places=2)
        self.assert_panel_matches_state()

    def test_panel_edits_keep_skew(self) -> None:
        """Angle, width and X edits in the panel leave a skewed layer's skew unchanged."""
        self.layer.set_transform(QTransform(1.0, 0.3, 0.0, 1.0, 50.0, 50.0))
        origin = self.outline.transformation_origin
        skew = extract_transform_parameters(self.layer.transform, origin).skew
        self.assertNotAlmostEqual(skew, 0.0, places=2)
        for field_name, value in ((ANGLE, 45.0), (WIDTH, LAYER_WIDTH * 1.5), (X, 75.0)):
            with self.subTest(field_name):
                self.panel.geometry_block.field(field_name).set_value(value)
                self.assertEqual(self.outline.transform(), self.layer.transform)
                params = extract_transform_parameters(self.layer.transform, origin)
                self.assertAlmostEqual(params.skew, skew, places=4)
                self.assert_panel_matches_state()
        params = extract_transform_parameters(self.layer.transform, origin)
        self.assertAlmostEqual(params.rotation, 45.0, places=2)
        self.assertAlmostEqual(self.tool.state.width, LAYER_WIDTH * 1.5, places=2)
        self.assertAlmostEqual(self.panel.x_position, 75.0, places=2)

    def test_panel_skew(self) -> None:
        """A panel skew edit changes only skew, keeps X and Y, and a positive value moves the top edge right."""
        before = self.tool.state
        top_left = self._scene_point_of(QPointF(0, 0))
        self.panel.geometry_block.field(SKEW).set_value(20.0)
        state = self.tool.state
        self.assertAlmostEqual(state.skew, 20.0, places=4)
        self.assert_points_equal(state.origin_pos, before.origin_pos)
        self.assertAlmostEqual(state.rotation, before.rotation, places=4)
        self.assertAlmostEqual(state.x_scale, before.x_scale, places=4)
        self.assertAlmostEqual(state.y_scale, before.y_scale, places=4)
        self.assertGreater(self._scene_point_of(QPointF(0, 0)).x(), top_left.x())
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assert_panel_matches_state()

    def test_panel_skew_is_clamped(self) -> None:
        """The skew field stops at MAX_SKEW."""
        self.panel.geometry_block.field(SKEW).set_value(200.0)
        self.assertAlmostEqual(self.tool.state.skew, MAX_SKEW, places=4)
        self.assert_panel_matches_state()

    def test_top_edge_skew_drag(self) -> None:
        """In rotate mode, dragging the top midpoint changes only skew, keeps the bottom edge fixed, and slides the
           midpoint to the cursor's position along the edge."""
        self.outline.mode = TRANSFORM_MODE_ROTATE
        bottom = [self._scene_point_of(QPointF(x, LAYER_HEIGHT)) for x in (0, LAYER_WIDTH)]
        start = self._handle_image_point(TOP_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(20, 3), start + QPoint(40, 6)])
        state = self.tool.state
        self.assertGreater(state.skew, 0.0)
        self.assertAlmostEqual(state.rotation, 0.0, places=4)
        self.assertAlmostEqual(state.x_scale, 1.0, places=4)
        self.assertAlmostEqual(state.y_scale, 1.0, places=4)
        for actual, expected in zip([self._scene_point_of(QPointF(x, LAYER_HEIGHT)) for x in (0, LAYER_WIDTH)],
                                    bottom):
            self.assert_points_equal(actual, expected)
        self.assert_points_equal(self._scene_point_of(QPointF(LAYER_WIDTH / 2, 0)), QPointF(start + QPoint(40, 0)))
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.assert_panel_matches_state()

    def test_side_edge_skew_drag(self) -> None:
        """In rotate mode, dragging the right midpoint keeps the left edge fixed, and reads back as a rotation."""
        self.outline.mode = TRANSFORM_MODE_ROTATE
        left = [self._scene_point_of(QPointF(0, y)) for y in (0, LAYER_HEIGHT)]
        start = self._handle_image_point(RIGHT_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(2, 15), start + QPoint(4, 30)])
        self.assertNotAlmostEqual(self.tool.state.rotation, 0.0, places=2)
        for actual, expected in zip([self._scene_point_of(QPointF(0, y)) for y in (0, LAYER_HEIGHT)], left):
            self.assert_points_equal(actual, expected)
        self.assert_panel_matches_state()

    def test_edge_scale_drag(self) -> None:
        """In scale mode, dragging the bottom midpoint changes only the y-scale and keeps the top edge fixed."""
        top = [self._scene_point_of(QPointF(x, 0)) for x in (0, LAYER_WIDTH)]
        start = self._handle_image_point(BOTTOM_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(30, 25), start + QPoint(60, 50)])
        state = self.tool.state
        self.assertAlmostEqual(state.y_scale, (LAYER_HEIGHT + 50) / LAYER_HEIGHT, delta=0.02)
        self.assertAlmostEqual(state.x_scale, 1.0, places=4)
        self.assertAlmostEqual(state.skew, 0.0, places=4)
        for actual, expected in zip([self._scene_point_of(QPointF(x, 0)) for x in (0, LAYER_WIDTH)], top):
            self.assert_points_equal(actual, expected)
        self.assert_panel_matches_state()

    def test_press_picks_nearest_handle(self) -> None:
        """On a layer small enough that a corner and an edge midpoint are both in range, a press picks the nearer."""
        self.layer.set_transform(QTransform.fromTranslate(LAYER_OFFSET.x(), LAYER_OFFSET.y()).scale(0.05, 0.05))
        corner = self._handle_image_point(TL_HANDLE_ID)
        midpoint = self._handle_image_point(TOP_HANDLE_ID)
        self.assertLess((midpoint - corner).manhattanLength(), 10)
        for target, nearer, farther in ((midpoint, TOP_HANDLE_ID, TL_HANDLE_ID),
                                        (corner, TL_HANDLE_ID, TOP_HANDLE_ID)):
            with self.subTest(nearer):
                self.mouse_press(target)
                self.assertTrue(self.outline._handles[nearer].isSelected())
                self.assertFalse(self.outline._handles[farther].isSelected())
                self.mouse_release(target)

    def test_moving_origin_keeps_layer_fixed(self) -> None:
        """Dragging the transformation origin handle moves the origin, not the layer."""
        corners = self._scene_corners()
        start = self._handle_image_point(ORIGIN_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(-40, -20), start + QPoint(-80, -40)])
        self.assertNotEqual(self.outline.transformation_origin,
                            QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2))
        for actual, expected in zip(self._scene_corners(), corners):
            self.assert_points_equal(actual, expected)
        self.assert_panel_matches_state()
        self.assert_points_equal(QPointF(self.panel.x_position, self.panel.y_position),
                                 self._scene_point_of(self.outline.transformation_origin))

    def test_origin_snaps_to_targets(self) -> None:
        """Dragging the origin handle near any of the nine snap targets lands exactly on it."""
        for x in (0, LAYER_WIDTH / 2, LAYER_WIDTH):
            for y in (0, LAYER_HEIGHT / 2, LAYER_HEIGHT):
                with self.subTest(target=(x, y)):
                    self.tool.set_transformation_origin(QPointF(LAYER_WIDTH / 2 + 7, LAYER_HEIGHT / 2 + 7))
                    target_scene = self._scene_point_of(QPointF(x, y))
                    self.outline.move_transformation_handle(ORIGIN_HANDLE_ID, target_scene + QPointF(3, -3))
                    self.assert_points_equal(self.outline.transformation_origin, QPointF(x, y))

    def test_origin_does_not_snap_between_targets(self) -> None:
        """Away from every snap target, the origin goes where it was dragged."""
        scene_pos = self._scene_point_of(QPointF(LAYER_WIDTH / 4, LAYER_HEIGHT / 4))
        self.outline.move_transformation_handle(ORIGIN_HANDLE_ID, scene_pos)
        self.assert_points_equal(self.outline.transformation_origin, QPointF(LAYER_WIDTH / 4, LAYER_HEIGHT / 4))

    def test_snapped_origin_follows_rotation(self) -> None:
        """Snap targets rotate with the layer, so a snapped corner can be placed by typing X and Y."""
        self.panel.geometry_block.field(ANGLE).set_value(30.0)
        corner = self._scene_point_of(QPointF(0, 0))
        self.outline.move_transformation_handle(ORIGIN_HANDLE_ID, corner + QPointF(2, 2))
        self.assert_points_equal(self.outline.transformation_origin, QPointF(0, 0))
        self.assert_points_equal(QPointF(self.panel.x_position, self.panel.y_position), corner)
        self.panel.geometry_block.field(X).set_value(20.0)
        self.panel.geometry_block.field(Y).set_value(30.0)
        self.assert_points_equal(self._scene_point_of(QPointF(0, 0)), QPointF(20.0, 30.0))

    def test_rotation_about_moved_origin(self) -> None:
        """After the origin handle moves, a panel rotation keeps the new origin's scene position fixed."""
        start = self._handle_image_point(ORIGIN_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(-80, -40)])
        origin = QPointF(self.outline.transformation_origin)
        origin_in_scene = self._scene_point_of(origin)
        self.panel.geometry_block.field(ANGLE).set_value(45.0)
        self.assert_points_equal(self._scene_point_of(origin), origin_in_scene)

    def test_corner_drag_rotates_about_origin(self) -> None:
        """In rotate mode, dragging a corner rotates the layer about the transformation origin."""
        self.outline.mode = TRANSFORM_MODE_ROTATE
        center = self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2))
        start = self._handle_image_point(BR_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(-30, 30), start + QPoint(-60, 60)])
        self.assertNotAlmostEqual(self.tool.state.rotation, 0.0, places=2)
        self.assert_points_equal(self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2)), center)

    def test_corner_drag_rotation_follows_cursor(self) -> None:
        """In rotate mode, the dragged corner ends up in the cursor's direction from the origin, including on
           unevenly scaled and flipped layers."""
        for label, transform in (('scaled', QTransform.fromTranslate(300, 300).scale(3.0, 0.5)),
                                 ('flipped', QTransform.fromTranslate(300, 300).scale(-1.0, 1.0))):
            with self.subTest(label):
                self.layer.set_transform(transform)
                self.outline.mode = TRANSFORM_MODE_ROTATE
                center = self._scene_point_of(QPointF(LAYER_WIDTH / 2, LAYER_HEIGHT / 2))
                start = self._handle_image_point(BR_HANDLE_ID)
                target = QPoint(round(center.x()), round(center.y()) + 150)
                self.mouse_drag([start, target])
                corner = self._scene_point_of(QPointF(LAYER_WIDTH, LAYER_HEIGHT))
                corner_angle = math.degrees(math.atan2(corner.y() - center.y(), corner.x() - center.x()))
                target_angle = math.degrees(math.atan2(target.y() - center.y(), target.x() - center.x()))
                self.assertAlmostEqual(corner_angle, target_angle, delta=0.5)

    def test_layer_size_change_keeps_origin(self) -> None:
        """When the active layer changes size, the transformation origin keeps its position relative to the layer
           bounds, and its handle stays on it."""
        start = self._handle_image_point(ORIGIN_HANDLE_ID)
        self.mouse_drag([start, start + QPoint(-50, -25)])
        origin = self.outline.transformation_origin
        relative_origin = QPointF(origin.x() / LAYER_WIDTH, origin.y() / LAYER_HEIGHT)
        self.assertNotEqual(relative_origin, QPointF(0.5, 0.5))
        bigger_image = QImage(LAYER_WIDTH * 2, LAYER_HEIGHT * 2, QImage.Format.Format_ARGB32_Premultiplied)
        bigger_image.fill(Qt.GlobalColor.red)
        self.layer.image = bigger_image
        self.assert_points_equal(self.outline.transformation_origin,
                                 QPointF(relative_origin.x() * LAYER_WIDTH * 2,
                                         relative_origin.y() * LAYER_HEIGHT * 2))
        handle = self.outline._handles[ORIGIN_HANDLE_ID]
        self.assert_points_equal(handle.rect().center(), self.outline.transformation_origin)

    def test_external_transform_change(self) -> None:
        """A transform change made outside the tool, such as an undo or a menu action, updates the outline and
           panel."""
        new_transform = QTransform.fromTranslate(10.0, 20.0).scale(2.0, 0.5)
        self.layer.set_transform(new_transform)
        self.assertEqual(self.outline.transform(), new_transform)
        self.assert_panel_matches_state()
        self.assertAlmostEqual(self.panel.x_position, 10.0 + LAYER_WIDTH, places=2)
        self.assertAlmostEqual(self.panel.layer_width, LAYER_WIDTH * 2.0, places=2)

    def test_undo_and_menu_rotate_readopt(self) -> None:
        """Undo and the menu's rotate change the layer from outside the tool, and the state follows each, keeping a
        moved origin."""
        self.tool.set_transformation_origin(QPointF(0.0, 0.0))
        self.panel.geometry_block.field(ANGLE).set_value(30.0)
        self.undo_stack.undo()
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assertAlmostEqual(self.tool.state.rotation, 0.0, places=4)
        self.assertEqual(self.tool.state.relative_origin, QPointF(0.0, 0.0))
        self.layer.rotate(90)
        self.assertEqual(self.outline.transform(), self.layer.transform)
        self.assertAlmostEqual(self.tool.state.rotation, 90.0, places=4)
        self.assert_points_equal(self.tool.state.origin_pos, self._scene_point_of(QPointF(0.0, 0.0)))
        self.assert_panel_matches_state()

    def test_perspective_layer(self) -> None:
        """A layer with a perspective transform is shown as it is, with the fields and canvas handles disabled, and
        Clear transform removes the perspective and enables them again."""
        perspective = QTransform(1.0, 0.0, 0.001, 0.0, 1.0, 0.0, 100.0, 150.0, 1.0)
        self.layer.set_transform(perspective)
        self.assertIsNone(self.tool.state)
        self.assertEqual(self.outline.transform(), perspective)
        self.assertFalse(self.panel.geometry_block.isEnabled())
        self.assertFalse(self.panel.banner.isHidden())
        self.assertFalse(self.outline.isEnabled())
        self.assertTrue(self.panel.clear_button.isEnabled())
        self.assertTrue(self.panel.revert_button.isEnabled())
        self.tool.set_x(5.0)
        self.assertEqual(self.layer.transform, perspective)
        self.panel.clear_button.click()
        self.assertEqual(self.layer.transform, QTransform())
        self.assertIsNotNone(self.tool.state)
        self.assertTrue(self.panel.geometry_block.isEnabled())
        self.assertTrue(self.panel.banner.isHidden())
        self.assertTrue(self.outline.isEnabled())
        self.assert_panel_matches_state()

    def test_select_perspective_layer(self) -> None:
        """Selecting a layer that already has a perspective transform raises no error, and Revert restores it after
        Clear transform."""
        image = QImage(LAYER_WIDTH, LAYER_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
        perspective = QTransform(1.0, 0.0, 0.0, 0.2, 1.0, 0.001, 0.0, 0.0, 1.0)
        other = self.image_stack.create_layer(image_data=image, transform=perspective)
        self.image_stack.active_layer = other
        self.assertIsNone(self.tool.state)
        self.assertFalse(self.panel.geometry_block.isEnabled())
        self.panel.clear_button.click()
        self.assertEqual(other.transform, QTransform())
        self.panel.revert_button.click()
        self.assertEqual(other.transform, perspective)
        self.assertIsNone(self.tool.state)

    def test_reset_transformation(self) -> None:
        """reset_transformation restores the transform the layer had when the tool loaded it, as one undo entry."""
        original = self.layer.transform
        self.panel.geometry_block.field(X).set_value(40.0)
        self.undo_stack.clear()
        self.tool.reset_transformation()
        self.assertEqual(self.layer.transform, original)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assert_points_equal(self._scene_point_of(QPointF()), QPointF(40.0 - LAYER_WIDTH / 2, LAYER_OFFSET.y()))

    def test_group_revert_after_move(self) -> None:
        """Revert restores a layer group's transform from when it was selected, after the group was moved."""
        group = self.image_stack.create_layer_group('group')
        self.image_stack.move_layer(self.layer, group, 0)
        self.image_stack.active_layer = group
        original = self.layer.transform
        self.panel.geometry_block.field(X).set_value(40.3)
        self.assertNotEqual(self.layer.transform, original)
        self.panel.revert_button.click()
        self.assertEqual(self.layer.transform, original)
        self.assert_panel_matches_state()

    def test_revert_after_layer_size_change(self) -> None:
        """Revert restores the transform from when the layer was selected, after the layer changed size."""
        original = self.layer.transform
        self.panel.geometry_block.field(X).set_value(40.0)
        bigger_image = QImage(LAYER_WIDTH * 2, LAYER_HEIGHT * 2, QImage.Format.Format_ARGB32_Premultiplied)
        bigger_image.fill(Qt.GlobalColor.red)
        self.layer.image = bigger_image
        self.panel.revert_button.click()
        self.assertEqual(self.layer.transform, original)

    def test_group_transform_ends_with_selection(self) -> None:
        """Transforming a layer group moves its layers, and once another layer is active, a layer added to the group
        keeps its own transform."""
        group = self.image_stack.create_layer_group('group')
        self.image_stack.move_layer(self.layer, group, 0)
        self.image_stack.active_layer = group
        self.undo_stack.clear()
        self.panel.geometry_block.field(X).set_value(40.0)
        self.assert_points_equal(self._scene_point_of(QPointF()), QPointF(40.0 - LAYER_WIDTH / 2, LAYER_OFFSET.y()))
        self.image_stack.active_layer = self.layer
        added = self.image_stack.create_layer('added', layer_parent=group, layer_index=0)
        self.assertEqual(added.transform, QTransform())
        self.undo_stack.undo()  # The layer creation
        self.undo_stack.undo()  # The active layer change
        self.undo_stack.undo()  # The group transform
        self.assert_points_equal(self._scene_point_of(QPointF()), QPointF(LAYER_OFFSET))

    def test_layer_click_activates_layer(self) -> None:
        """Clicking another layer on the canvas, outside the active layer's outline, makes it active."""
        other_image = QImage(50, 50, QImage.Format.Format_ARGB32_Premultiplied)
        other_image.fill(Qt.GlobalColor.blue)
        other = self.image_stack.create_layer(image_data=other_image, transform=QTransform.fromTranslate(400, 400))
        self.image_stack.active_layer = self.layer
        self.mouse_drag([QPoint(420, 420)])
        self.assertEqual(self.image_stack.active_layer, other)
        self.assertEqual(self.outline.rect(), QRectF(0, 0, 50, 50))
        self.assertEqual(self.outline.transformation_origin, QPointF(25, 25))

    def _create_blue_layer_over_active(self):
        blue_image = QImage(50, 50, QImage.Format.Format_ARGB32_Premultiplied)
        blue_image.fill(Qt.GlobalColor.blue)
        return self.image_stack.create_layer(image_data=blue_image, transform=QTransform.fromTranslate(400, 400))

    def test_layer_click_picks_topmost_overlapping_layer(self) -> None:
        """Clicking where two layers overlap outside the active layer activates the upper one."""
        lower = self._create_blue_layer_over_active()
        self.image_stack.active_layer = lower  # New layers are inserted just above the active layer.
        upper = self._create_blue_layer_over_active()
        self.image_stack.active_layer = self.layer
        self.mouse_drag([QPoint(420, 420)])
        self.assertEqual(self.image_stack.active_layer, upper)
        self.assertNotEqual(self.image_stack.active_layer, lower)

    def test_layer_click_skips_hidden_layer(self) -> None:
        """A hidden layer is never activated by a canvas click, so the click picks the visible layer beneath it."""
        lower = self._create_blue_layer_over_active()
        self.image_stack.active_layer = lower  # New layers are inserted just above the active layer.
        upper = self._create_blue_layer_over_active()
        upper.visible = False
        self.image_stack.active_layer = self.layer
        self.mouse_drag([QPoint(420, 420)])
        self.assertEqual(self.image_stack.active_layer, lower)

    def test_temporary_ratio_lock_reaches_outline(self) -> None:
        """Holding the fixed-aspect modifier keeps canvas edits at the layer's ratio without changing the stored
        "Keep aspect ratio" setting."""
        block = self.panel.geometry_block
        block.set_temporary_lock(True)
        self.assertTrue(self.tool._ratio_locked)
        self.assertFalse(self.panel.preserve_aspect_ratio)
        self.tool.set_width(LAYER_WIDTH * 2.0)
        self.assertAlmostEqual(self.tool.state.height, LAYER_HEIGHT * 2.0, places=2)
        block.set_temporary_lock(False)
        self.assertFalse(self.tool._ratio_locked)

    def test_ratio_lock_survives_layer_change(self) -> None:
        """With "Keep aspect ratio" on, canvas edits to the next selected layer keep its ratio."""
        image = QImage(LAYER_WIDTH, LAYER_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
        other_layer = self.image_stack.create_layer(image_data=image)
        self.panel.geometry_block.set_ratio_locked(True)
        self.image_stack.active_layer = other_layer
        self.assertTrue(self.tool._ratio_locked)
        self.tool.set_width(LAYER_WIDTH * 2.0)
        self.assertAlmostEqual(self.tool.state.height, LAYER_HEIGHT * 2.0, places=2)


    def test_right_click_lists_layers_under_cursor(self) -> None:
        """Right-click lists the layers under the cursor, topmost first, and choosing one makes it active."""
        image = QImage(LAYER_WIDTH, LAYER_HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.blue)
        upper = self.image_stack.create_layer('upper', image, transform=QTransform.fromTranslate(
            LAYER_OFFSET.x(), LAYER_OFFSET.y()))
        self.image_stack.active_layer = upper
        point = LAYER_OFFSET + QPoint(20, 20)
        self.mouse_drag([point], Qt.MouseButton.RightButton)
        menu = self.tool._layer_menu
        self.assertIsInstance(menu, QMenu)
        actions = menu.actions()
        self.assertEqual([action.text() for action in actions], [upper.name, self.layer.name])
        actions[1].trigger()
        self.assertIs(self.image_stack.active_layer, self.layer)


if __name__ == '__main__':
    unittest.main()