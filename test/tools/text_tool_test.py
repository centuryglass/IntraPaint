"""Tests the text tool through mouse input on the canvas and edits in its control panel."""
from PySide6.QtCore import QPoint, QPointF, QRect, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QTransform

from intrapaint.config.cache import Cache

from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.text_rect import TextRect
from intrapaint.tools.layer_transform_tool import LayerTransformTool
from intrapaint.tools.text_tool import TextTool, MIN_DRAG_SIZE
from intrapaint.ui.input_fields.geometry_block import HEIGHT, WIDTH, X, Y
from intrapaint.ui.graphics_items.placement_outline import PlacementOutline
from intrapaint.ui.panel.tool_control_panels.text_tool_panel import PAINT_COLOR, PAINT_GRADIENT, TextToolPanel
from intrapaint.util.visual.gradient import Gradient
from intrapaint.util.visual.geometry_utils import panel_position
from test.tools.tool_test_case import ToolTestCase

DRAG_START = QPoint(50, 60)
DRAG_END = QPoint(150, 140)
DRAG_BOUNDS = QRect(DRAG_START, DRAG_END)
GRADIENT_BACKGROUND_IMAGE_PATH = 'test/resources/test_images/text_tool/gradient_background.png'
RED_TO_BLUE = Gradient(stops=((0.0, QColor(Qt.GlobalColor.red)), (1.0, QColor(Qt.GlobalColor.blue))),
                       follows_color_pair=False, angle=45.0)
GREEN_TO_WHITE = Gradient(stops=((0.0, QColor(Qt.GlobalColor.green)), (1.0, QColor(Qt.GlobalColor.white))),
                          follows_color_pair=False)


class TextToolTest(ToolTestCase):
    """Tests text layer creation, selection, editing and movement with the text tool, and their undo history."""

    def setUp(self) -> None:
        super().setUp()
        self.tool = TextTool(self.image_stack, self.image_viewer, self.app_config, self.cache, self.key_config)
        self.tool_controller.add_tool(self.tool)
        self.activate_tool(self.tool)
        self.panel: TextToolPanel = self.tool._control_panel
        self.outline: PlacementOutline = self.tool._placement_outline
        self.undo_stack.clear()

    def _drag_new_layer(self) -> TextLayer:
        self.mouse_drag([DRAG_START, (DRAG_START + DRAG_END) / 2, DRAG_END])
        layer = self.image_stack.active_layer
        assert isinstance(layer, TextLayer)
        return layer

    def _add_text_layer(self, bounds: QRect, text: str = 'Text') -> TextLayer:
        """Adds a text layer with a filled background outside the tool, so clicks anywhere in it hit content."""
        text_rect = TextRect()
        text_rect.text = text
        text_rect.size = bounds.size()
        text_rect.fill_background = True
        layer = self.image_stack.create_text_layer(text_rect)
        layer.set_transform(QTransform.fromTranslate(bounds.x(), bounds.y()))
        return layer

    def assert_panel_matches_layer(self, layer: TextLayer) -> None:
        """Asserts that the panel and placement outline show the layer's text, size and offset."""
        self.assertEqual(self.panel.text_rect.text, layer.text_rect.text)
        self.assertEqual(self.panel._text_box.value(), layer.text_rect.text)
        self.assertEqual(self.panel.text_rect.size, layer.size)
        self.assertEqual(self.panel.offset, panel_position(layer.bounds, layer.transform).toPoint())
        self.assertEqual(self.outline.outline_size, QSizeF(layer.size))
        self.assertEqual(self.outline.offset, layer.offset)

    def test_drag_creates_layer(self) -> None:
        """Dragging over empty canvas creates one text layer covering the dragged area, in one undo step that restores
        the previous active layer."""
        previous_active = self.image_stack.active_layer
        layer = self._drag_new_layer()
        self.assertEqual(self.image_stack.text_layers, [layer])
        self.assertEqual(layer.transformed_bounds, DRAG_BOUNDS.adjusted(0, 0, -1, -1))
        self.assertIs(self.tool._text_layer, layer)
        self.assertTrue(self.outline.isVisible())
        self.assert_panel_matches_layer(layer)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.image_stack.text_layers, [])
        self.assertIs(self.image_stack.active_layer, previous_active)
        self.assertIsNone(self.tool._text_layer)
        self.assertFalse(self.outline.isVisible())

    def test_click_creates_nothing(self) -> None:
        """A click, or a drag no larger than MIN_DRAG_SIZE, on empty canvas creates no layer."""
        self.mouse_drag([DRAG_START])
        self.mouse_drag([DRAG_START, DRAG_START + QPoint(MIN_DRAG_SIZE, MIN_DRAG_SIZE)])
        self.assertEqual(self.image_stack.text_layers, [])
        self.assertEqual(self.undo_stack.undo_count(), 0)

    def test_thin_drag_creates_nothing(self) -> None:
        """A drag that is wide or tall but not both, leaving zero width or height, creates no layer."""
        self.mouse_drag([DRAG_START, DRAG_START + QPoint(100, 0)])
        self.mouse_drag([DRAG_START, DRAG_START + QPoint(0, 100)])
        self.assertEqual(self.image_stack.text_layers, [])
        self.assertEqual(self.undo_stack.undo_count(), 0)

    def test_click_selects_layer(self) -> None:
        """Clicking an inactive text layer makes it active and loads it into the panel without editing either layer."""
        first = self._add_text_layer(QRect(20, 20, 80, 40), 'First')
        second = self._add_text_layer(QRect(200, 200, 80, 40), 'Second')
        self.image_stack.active_layer = second
        self.assertIs(self.tool._text_layer, second)
        self.mouse_drag([QPoint(40, 30)])
        self.assertIs(self.image_stack.active_layer, first)
        self.assertIs(self.tool._text_layer, first)
        self.assert_panel_matches_layer(first)
        self.assertEqual(first.text_rect.text, 'First')
        self.assertEqual(second.text_rect.text, 'Second')

    def test_drag_new_layer_beside_active(self) -> None:
        """Dragging outside the active text layer creates a second layer and leaves the first unchanged."""
        first = self._add_text_layer(QRect(300, 300, 80, 40), 'First')
        second = self._drag_new_layer()
        self.assertIsNot(first, second)
        self.assertEqual(len(self.image_stack.text_layers), 2)
        self.assertEqual(first.text_rect.text, 'First')
        self.assertEqual(first.transformed_bounds, QRect(300, 300, 80, 40))
        self.assertIs(self.tool._text_layer, second)

    def test_typing_edits_layer(self) -> None:
        """Text typed into the panel goes to the active layer, and edits until the text box loses focus are one undo
        step."""
        layer = self._drag_new_layer()
        self.undo_stack.clear()
        self.panel._text_box.setPlainText('Hello')
        self.panel._text_box.setPlainText('Hello world')
        self.panel._text_box.focus_lost.emit()
        self.assertEqual(layer.text_rect.text, 'Hello world')
        self.assertEqual(layer.name, '"Hello worl..."')
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(layer.text_rect.text, '')

    def test_undo_updates_panel(self) -> None:
        """Undoing and redoing a text edit updates the panel and outline to match the layer."""
        layer = self._drag_new_layer()
        self.panel._text_box.setPlainText('Hello')
        self.panel._text_box.focus_lost.emit()
        text_rect = self.panel.text_rect
        text_rect.size = QSize(60, 30)
        self.panel.text_rect = text_rect
        self.assertEqual(layer.size, QSize(60, 30))
        self.undo_stack.undo()
        self.assert_panel_matches_layer(layer)
        self.undo_stack.undo()
        self.assert_panel_matches_layer(layer)
        self.assertEqual(layer.text_rect.text, '')
        self.undo_stack.redo()
        self.assert_panel_matches_layer(layer)
        self.assertEqual(layer.text_rect.text, 'Hello')

    def test_panel_size_fields(self) -> None:
        """The panel's width and height fields resize the layer, including a height equal to the width."""
        layer = self._drag_new_layer()
        width = layer.size.width()
        self.panel.geometry_block.field(HEIGHT).set_value(width)
        self.assertEqual(layer.size, QSize(width, width))
        self.panel.geometry_block.field(WIDTH).set_value(width + 20)
        self.assertEqual(layer.size, QSize(width + 20, width))
        self.assert_panel_matches_layer(layer)

    def test_panel_offset_moves_layer(self) -> None:
        """The panel's X and Y fields move the layer and its outline, one undo step per field."""
        layer = self._drag_new_layer()
        self.undo_stack.clear()
        self.panel.geometry_block.field(X).set_value(10)
        self.panel.geometry_block.field(Y).set_value(20)
        self.assertEqual(layer.offset, QPointF(10, 20))
        self.assert_panel_matches_layer(layer)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.undo_stack.undo()
        self.assertEqual(layer.offset, QPointF(10, DRAG_START.y()))
        self.assert_panel_matches_layer(layer)

    def test_drag_moves_active_layer(self) -> None:
        """Dragging inside the active layer moves it by the drag distance without creating a layer."""
        layer = self._drag_new_layer()
        start = DRAG_START + QPoint(20, 20)
        self.mouse_drag([start, start + QPoint(5, 5), start + QPoint(20, 30)])
        self.assertEqual(self.image_stack.text_layers, [layer])
        self.assertEqual(layer.offset, QPointF(DRAG_START + QPoint(20, 30)))
        self.assertEqual(layer.size, DRAG_BOUNDS.size() - QSize(1, 1))
        self.assert_panel_matches_layer(layer)

    def test_drag_move_is_one_undo_step(self) -> None:
        """One drag that moves the active layer adds one undo entry."""
        self._drag_new_layer()
        self.undo_stack.clear()
        start = DRAG_START + QPoint(20, 20)
        self.mouse_drag([start, start + QPoint(5, 5), start + QPoint(20, 30)])
        self.assertEqual(self.undo_stack.undo_count(), 1)

    def test_layer_transform_updates_panel(self) -> None:
        """Moving the layer outside the tool, and undoing the move, updates the panel's offset."""
        layer = self._drag_new_layer()
        layer.transform = QTransform.fromTranslate(5, 6)
        self.assert_panel_matches_layer(layer)
        self.undo_stack.undo()
        self.assertEqual(self.panel.offset, DRAG_START)

    def test_locked_layer_disables_controls(self) -> None:
        """Locking the active text layer disables the panel and outline, and unlocking enables them."""
        layer = self._drag_new_layer()
        layer.set_locked(True)
        self.assertFalse(self.panel.isEnabled())
        self.assertFalse(self.outline.isEnabled())
        layer.set_locked(False)
        self.assertTrue(self.panel.isEnabled())
        self.assertTrue(self.outline.isEnabled())

    def test_deactivate_disconnects_layer(self) -> None:
        """Switching tools disconnects the layer, and switching back reconnects the still-active layer."""
        layer = self._drag_new_layer()
        transform_tool = LayerTransformTool(self.image_stack, self.image_viewer, self.cache, self.key_config)
        self.tool_controller.add_tool(transform_tool)
        self.activate_tool(transform_tool)
        self.assertIsNone(self.tool._text_layer)
        self.activate_tool(self.tool)
        self.assertIs(self.tool._text_layer, layer)
        self.assert_panel_matches_layer(layer)

    def _activate_transform_tool(self) -> LayerTransformTool:
        transform_tool = LayerTransformTool(self.image_stack, self.image_viewer, self.cache, self.key_config)
        self.tool_controller.add_tool(transform_tool)
        self.activate_tool(transform_tool)
        return transform_tool

    def _transformed_layers(self) -> list[tuple[str, TextLayer]]:
        """Returns a text layer for each kind of transform, all created by drag with the text tool."""
        layers: list[tuple[str, TextLayer]] = []
        for label, change in (('translated', lambda _: None),
                              ('rotated 90', lambda layer: layer.rotate(90)),
                              ('rotated 45', lambda layer: layer.rotate(45)),
                              ('scaled', lambda layer: setattr(layer, 'transform', layer.transform
                                                               * QTransform.fromScale(1.5, 0.5))),
                              ('flipped', lambda layer: layer.flip_vertical())):
            layer = self._drag_new_layer()
            change(layer)
            layers.append((label, layer))
        return layers

    def test_position_matches_transform_tool_at_corner(self) -> None:
        """For translated, rotated, scaled and flipped text layers, the text tool's X and Y are the transform
           tool's with its origin snapped to the layer's top-left corner, rounded to whole pixels."""
        for label, layer in self._transformed_layers():
            with self.subTest(label):
                self.image_stack.active_layer = layer
                self.activate_tool(self.tool)
                text_tool_position = self.panel.offset
                transform_tool = self._activate_transform_tool()
                transform_tool.set_transformation_origin(QPointF(layer.bounds.topLeft()))
                panel = transform_tool._control_panel
                self.assertEqual(text_tool_position, QPointF(panel.x_position, panel.y_position).toPoint())

    def test_position_stable_under_rotation(self) -> None:
        """Rotating a text layer about its top-left corner leaves the text tool's X and Y unchanged."""
        layer = self._drag_new_layer()
        before = self.panel.offset
        layer.set_transform(QTransform.fromTranslate(before.x(), before.y()).rotate(30))
        self.activate_tool(self.tool)
        self.assertEqual(self.panel.offset, before)

    def test_rotated_position_set_in_text_tool(self) -> None:
        """Setting X and Y in the text tool on a rotated layer moves its top-left corner there without rotating it,
           and the transform tool reads the same values back at that corner."""
        layer = self._drag_new_layer()
        layer.rotate(90)
        rotation = (layer.transform.m11(), layer.transform.m12(), layer.transform.m21(), layer.transform.m22())
        self.panel.geometry_block.field(X).set_value(30)
        self.panel.geometry_block.field(Y).set_value(40)
        self.assertEqual(self.panel.offset, QPoint(30, 40))
        self.assertEqual(layer.transform.map(QPointF(layer.bounds.topLeft())), QPointF(30, 40))
        self.assertEqual((layer.transform.m11(), layer.transform.m12(), layer.transform.m21(),
                          layer.transform.m22()), rotation)
        transform_tool = self._activate_transform_tool()
        transform_tool.set_transformation_origin(QPointF(layer.bounds.topLeft()))
        panel = transform_tool._control_panel
        self.assertEqual(QPointF(panel.x_position, panel.y_position), QPointF(30, 40))

    def test_gradient_background_golden(self) -> None:
        """The Gradient fill choice fills a new layer's box with the secondary shared gradient, fitted to the box."""
        self.cache.set(Cache.GRADIENT_SECONDARY, RED_TO_BLUE.serialize())
        layer = self._drag_new_layer()
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.assertEqual(RED_TO_BLUE, layer.text_rect.background_gradient)
        self.assertTrue(layer.text_rect.fill_background)
        self.assert_image_matches_golden(layer.image, GRADIENT_BACKGROUND_IMAGE_PATH)

    def test_gradient_off_and_undo_restore_rendering(self) -> None:
        """Turning the text gradient off, or undoing a gradient change, restores the earlier rendering."""
        self.cache.set(Cache.GRADIENT, RED_TO_BLUE.serialize())
        layer = self._drag_new_layer()
        self.panel._text_box.setPlainText('MMMM')
        self.undo_stack.end_gesture()
        plain = layer.image.copy()
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self.undo_stack.end_gesture()
        red_to_blue = layer.image.copy()
        self.assertNotEqual(plain, red_to_blue)
        self.cache.set(Cache.GRADIENT, GREEN_TO_WHITE.serialize())
        self.undo_stack.end_gesture()
        self.assertEqual(GREEN_TO_WHITE, layer.text_rect.text_gradient)
        self.undo_stack.undo()
        self.assertEqual(RED_TO_BLUE, layer.text_rect.text_gradient)
        self.assert_images_equal(layer.image, red_to_blue)
        self.undo_stack.undo()
        self.assertIsNone(layer.text_rect.text_gradient)
        self.assert_images_equal(layer.image, plain)
        self.undo_stack.redo()
        self.panel.text_paint_control.set_value(PAINT_COLOR)
        self.assertIsNone(layer.text_rect.text_gradient)
        self.assert_images_equal(layer.image, plain)

    def test_activating_a_layer_loads_its_gradients(self) -> None:
        """Clicking a text layer with gradients writes them to the shared keys the editor edits, without an undo step
        and without changing the layer."""
        other = self._drag_new_layer()
        text_rect = TextRect()
        text_rect.size = QSize(60, 40)
        text_rect.fill_background = True
        text_rect.text_gradient = RED_TO_BLUE
        text_rect.background_gradient = GREEN_TO_WHITE
        layer = self.image_stack.create_text_layer(text_rect)
        self.undo_stack.clear()
        self.tool._connect_text_layer(layer)
        self.assertEqual(RED_TO_BLUE.serialize(), self.cache.get(Cache.GRADIENT))
        self.assertEqual(GREEN_TO_WHITE.serialize(), self.cache.get(Cache.GRADIENT_SECONDARY))
        self.assertEqual(PAINT_GRADIENT, self.panel.text_paint_control.value())
        self.assertEqual(PAINT_GRADIENT, self.panel.fill_control.value())
        self.assertEqual(text_rect.serialize(), layer.text_rect.serialize())
        self.assertIsNone(other.text_rect.text_gradient)
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_shared_gradient_edits_skip_inactive_tool_layers(self) -> None:
        """Changing a shared gradient while another tool is active leaves text layers as they were."""
        self.cache.set(Cache.GRADIENT, RED_TO_BLUE.serialize())
        layer = self._drag_new_layer()
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self._activate_transform_tool()
        self.cache.set(Cache.GRADIENT, GREEN_TO_WHITE.serialize())
        self.assertEqual(RED_TO_BLUE, layer.text_rect.text_gradient)

    def test_delegation_keeps_shared_gradient_changes(self) -> None:
        """A shared gradient changed while another tool takes over input reaches the active layer when the text tool
        resumes, and an unchanged one leaves the layer's gradient alone."""
        self.cache.set(Cache.GRADIENT, RED_TO_BLUE.serialize())
        self.cache.set(Cache.GRADIENT_SECONDARY, RED_TO_BLUE.serialize())
        layer = self._drag_new_layer()
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.tool.is_active = False
        self.cache.set(Cache.GRADIENT, GREEN_TO_WHITE.serialize())
        self.tool.reactivate_after_delegation()
        self.assertEqual(GREEN_TO_WHITE, layer.text_rect.text_gradient)
        self.assertEqual(RED_TO_BLUE, layer.text_rect.background_gradient)
