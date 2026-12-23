"""Tests the ImageLayer class"""
import sys

from PySide6.QtCore import QSize, QRect, QPoint, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QTransform, Qt, QPainterPath, QPolygonF
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.image_utils import image_is_fully_transparent, create_transparent_image, \
    image_content_bounds, image_data_as_numpy_8bit, ARGB32_ALPHA
from test.base_test_case import IntraPaintTestCase

IMG_SIZE = QSize(512, 512)
LAYER_NAME = 'test layer'
INIT_IMAGE = 'test/resources/test_images/source.png'
TRANSFORM_TEST_IMAGE = 'test/resources/test_images/render_transform_1.png'
app = QApplication.instance() or QApplication(sys.argv)

class ImageLayerTest(IntraPaintTestCase):
    """Tests the ImageLayer class"""

    def setUp(self) -> None:
        super().setUp()
        self.image_layer = ImageLayer(IMG_SIZE, LAYER_NAME, self.undo_stack)

        self.name_changed_mock = self.connect_mock(self.image_layer.name_changed)
        self.visibility_changed_mock = self.connect_mock(self.image_layer.visibility_changed)
        self.content_changed_mock = self.connect_mock(self.image_layer.content_changed)
        self.opacity_changed_mock = self.connect_mock(self.image_layer.opacity_changed)
        self.size_changed_mock = self.connect_mock(self.image_layer.size_changed)
        self.composition_changed_mock = self.connect_mock(self.image_layer.composition_mode_changed)
        self.z_value_changed_mock = self.connect_mock(self.image_layer.z_value_changed)
        self.lock_changed_mock = self.connect_mock(self.image_layer.lock_changed)
        self.alpha_lock_changed_mock = self.connect_mock(self.image_layer.alpha_lock_changed)

    def assert_no_signals(self) -> None:
        self.name_changed_mock.assert_not_called()
        self.visibility_changed_mock.assert_not_called()
        self.content_changed_mock.assert_not_called()
        self.opacity_changed_mock.assert_not_called()
        self.size_changed_mock.assert_not_called()
        self.composition_changed_mock.assert_not_called()
        self.z_value_changed_mock.assert_not_called()
        self.lock_changed_mock.assert_not_called()
        self.alpha_lock_changed_mock.assert_not_called()

    def test_init_properties(self) -> None:
        """Check that all initial properties behave as expected."""
        self.assertEqual(self.image_layer.name, LAYER_NAME)
        self.assertEqual(self.image_layer.size, IMG_SIZE)
        self.assertTrue(self.image_layer.visible)
        self.assertEqual(self.image_layer.opacity, 1.0)
        self.assertEqual(self.image_layer.composition_mode, CompositeMode.NORMAL)
        self.assertFalse(self.image_layer.locked)
        self.assertFalse(self.image_layer.alpha_locked)
        self.assertTrue(self.image_layer.transform.isIdentity())
        self.assert_no_signals()

    def test_set_image(self) -> None:
        """Test setting content with a QImage through the image property"""
        new_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.assertNotEqual(new_image, self.image_layer.size)
        init_image = self.image_layer.image
        self.assertNotEqual(new_image, init_image)
        self.assertTrue(image_is_fully_transparent(init_image))
        self.assert_no_signals()
        undo_count = self.undo_stack.undo_count()

        self.image_layer.image = new_image
        self.content_changed_mock.assert_called()
        self.size_changed_mock.assert_called_once()
        self.assertEqual(self.undo_stack.undo_count(), undo_count + 1)
        final_image = self.image_layer.image
        self.assertNotEqual(final_image, init_image)
        self.assertEqual(final_image, new_image)

    def test_alpha_lock(self) -> None:
        """Painting on an alpha-locked layer doesn't change its transparent areas."""
        self.image_layer.set_alpha_locked(True)
        with self.image_layer.borrow_image() as image:
            image.fill(Qt.GlobalColor.red)
        self.assertTrue(image_is_fully_transparent(self.image_layer.image))

    def test_alpha_lock_after_empty_undo(self) -> None:
        """Undo with nothing to undo doesn't switch off alpha lock enforcement."""
        self.undo_stack.undo()
        self.image_layer.set_alpha_locked(True)
        with self.image_layer.borrow_image() as image:
            image.fill(Qt.GlobalColor.red)
        self.assertTrue(image_is_fully_transparent(self.image_layer.image))

    def _alpha_locked_ellipse_layer(self) -> QImage:
        """Gives the layer a red ellipse on transparency, locks its alpha and clears the undo history."""
        self.image_layer.set_alpha_locked(False)
        image = create_transparent_image(IMG_SIZE)
        painter = QPainter(image)
        painter.setBrush(Qt.GlobalColor.red)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRect(100, 100, 300, 300))
        painter.end()
        self.image_layer.set_image(image)
        self.image_layer.set_alpha_locked(True)
        self.undo_stack.clear()
        return self.image_layer.image

    def _assert_alpha_matches(self, expected: QImage, offset: QPoint = QPoint()) -> None:
        """Asserts the layer's alpha equals expected's alpha, with expected placed at offset within the layer."""
        alpha = image_data_as_numpy_8bit(self.image_layer.image)[:, :, ARGB32_ALPHA]
        expected_alpha = image_data_as_numpy_8bit(expected)[:, :, ARGB32_ALPHA]
        region = alpha[offset.y():offset.y() + expected.height(), offset.x():offset.x() + expected.width()]
        self.assertTrue((region == expected_alpha).all())
        outside = alpha.copy()
        outside[offset.y():offset.y() + expected.height(), offset.x():offset.x() + expected.width()] = 0
        self.assertFalse(outside.any())

    def _assert_alpha_lock_kept(self, insert_bounds: QRect) -> None:
        """Inserting blue into insert_bounds keeps the layer's alpha and recolors it, through undo and redo."""
        before = self._alpha_locked_ellipse_layer()
        patch = QImage(insert_bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
        patch.fill(QColor(0, 0, 255, 128))
        self.image_layer.insert_image_content(patch, insert_bounds, QPainter.CompositionMode.CompositionMode_Source)
        after = self.image_layer.image
        self._assert_alpha_matches(before)
        self.assertEqual(self.image_layer.size, IMG_SIZE)
        changed_point = insert_bounds.intersected(QRect(200, 200, 100, 100)).center()
        self.assertEqual(QColor(0, 0, 255), self.image_layer.image.pixelColor(changed_point))
        self.undo_stack.undo()
        self.assertEqual(before, self.image_layer.image)
        self.undo_stack.redo()
        self.assertEqual(after, self.image_layer.image)

    def test_alpha_lock_insert_inside_bounds(self) -> None:
        """Inserting content inside an alpha-locked layer recolors it without changing its alpha."""
        self._assert_alpha_lock_kept(QRect(150, 150, 200, 200))

    def test_alpha_lock_insert_past_bounds(self) -> None:
        """Inserting content reaching past an alpha-locked layer neither grows the layer nor changes its alpha."""
        self._assert_alpha_lock_kept(QRect(200, 200, 512, 512))
        self._assert_alpha_lock_kept(QRect(-100, -100, 512, 512))

    def test_alpha_lock_insert_scaled_past_bounds(self) -> None:
        """Content scaled to fit an area past an alpha-locked layer keeps the layer's alpha and lands in place."""
        before = self._alpha_locked_ellipse_layer()
        patch = create_transparent_image(QSize(256, 256))
        painter = QPainter(patch)
        painter.fillRect(QRect(0, 0, 128, 256), Qt.GlobalColor.blue)
        painter.fillRect(QRect(128, 0, 128, 256), Qt.GlobalColor.green)
        painter.end()
        self.image_layer.insert_image_content(patch, QRect(0, 0, 600, 600))
        self._assert_alpha_matches(before)
        self.assertEqual(QColor(0, 0, 255), self.image_layer.image.pixelColor(QPoint(250, 250)))
        self.assertEqual(QColor(Qt.GlobalColor.green), self.image_layer.image.pixelColor(QPoint(350, 250)))

    def test_alpha_lock_insert_outside_bounds(self) -> None:
        """Inserting content entirely outside an alpha-locked layer changes nothing."""
        before = self._alpha_locked_ellipse_layer()
        patch = QImage(QSize(64, 64), QImage.Format.Format_ARGB32_Premultiplied)
        patch.fill(Qt.GlobalColor.blue)
        self.image_layer.insert_image_content(patch, QRect(QPoint(600, 600), patch.size()))
        self.assertEqual(before, self.image_layer.image)
        self.assertEqual(self.image_layer.size, IMG_SIZE)

    def test_alpha_lock_insert_without_undo(self) -> None:
        """Inserting content without undo history keeps an alpha-locked layer's alpha."""
        before = self._alpha_locked_ellipse_layer()
        patch = QImage(QSize(200, 200), QImage.Format.Format_ARGB32_Premultiplied)
        patch.fill(Qt.GlobalColor.blue)
        self.image_layer.insert_image_content(patch, QRect(QPoint(150, 150), patch.size()),
                                              register_to_undo_history=False)
        self._assert_alpha_matches(before)
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_alpha_lock_set_image(self) -> None:
        """Replacing an alpha-locked layer's image keeps the layer's alpha, and undo puts back the old image."""
        before = self._alpha_locked_ellipse_layer()
        replacement = QImage(IMG_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        replacement.fill(Qt.GlobalColor.blue)
        self.image_layer.image = replacement
        self._assert_alpha_matches(before)
        self.undo_stack.undo()
        self.assertEqual(before, self.image_layer.image)

    def test_locked_layer_visibility_toggles(self) -> None:
        """Locking a layer never blocks showing or hiding it, and each visibility change undoes."""
        self.image_layer.set_locked(True)
        self.image_layer.visible = False
        self.assertFalse(self.image_layer.visible)
        self.undo_stack.undo()
        self.assertTrue(self.image_layer.visible)
        self.image_layer.visible = True
        self.assertTrue(self.image_layer.visible)

    def _paint_test_content(self) -> QImage:
        image = create_transparent_image(IMG_SIZE)
        painter = QPainter(image)
        painter.fillRect(QRect(40, 60, 100, 80), Qt.GlobalColor.red)
        painter.end()
        self.image_layer.set_image(image)
        self.undo_stack.clear()
        return image

    def test_crop_to_bounds_undo(self) -> None:
        """Cropping keeps the area's content and moves the layer, and undo puts back the whole image and transform."""
        image = self._paint_test_content()
        bounds = QRect(30, 50, 200, 100)
        self.image_layer.crop_to_bounds(bounds, False)
        self.assertEqual(self.image_layer.size, bounds.size())
        self.assertEqual(self.image_layer.image, image.copy(bounds))
        self.assertEqual(self.image_layer.transformed_bounds, bounds)
        self.undo_stack.undo()
        self.assertEqual(self.image_layer.image, image)
        self.assertTrue(self.image_layer.transform.isIdentity())

    def test_save_and_restore_state(self) -> None:
        """A saved state restores the layer's image and properties."""
        image = self._paint_test_content()
        state = self.image_layer.save_state()
        self.image_layer.set_image(create_transparent_image(QSize(10, 10)))
        self.image_layer.set_opacity(0.5)
        self.image_layer.restore_state(state)
        self.assertEqual(self.image_layer.image, image)
        self.assertEqual(self.image_layer.opacity, 1.0)

    def test_borrow_image(self) -> None:
        """Test setting content with a QImage when using the borrow_image method"""
        new_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.assertNotEqual(new_image, self.image_layer.size)
        init_image = self.image_layer.image
        self.assertNotEqual(new_image, init_image)
        self.assertTrue(image_is_fully_transparent(init_image))
        self.assert_no_signals()
        self.assertEqual(0, self.undo_stack.undo_count())

        with self.image_layer.borrow_image() as edited_image:
            painter = QPainter(edited_image)
            painter.drawImage(QPoint(), new_image)
            painter.end()

        self.size_changed_mock.assert_not_called()
        self.content_changed_mock.assert_called_once()
        self.assertEqual(1, self.undo_stack.undo_count())
        expected_image = new_image.copy(QRect(QPoint(), IMG_SIZE))
        final_image = self.image_layer.image
        self.assertNotEqual(final_image, init_image)
        self.assertEqual(expected_image, final_image)

    # Render testing, no base image:

    def test_basic_render(self) -> None:
        """Test basic rendering with no complicating factors."""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        render = self.image_layer.render_to_new_image()
        self.assertEqual(init_image, render)

    def test_bounded_render(self) -> None:
        """Test rendering when image bounds are defined."""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        bounds = QRect(50, 5, 100, 150)
        expected_image = self.image_layer.image.copy(bounds)
        render = self.image_layer.render_to_new_image(inner_bounds=bounds)
        self.assert_images_equal(render, expected_image)

    def test_transformed_render(self) -> None:
        """Test rendering when a transformation is provided."""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        transform = (QTransform.fromTranslate(5, 10) * QTransform.fromScale(.5, 1)
                     * QTransform().rotate(50))

        source_bounds = QRect(QPoint(), init_image.size())
        final_bounds = map_rect_precise(source_bounds, transform).toAlignedRect()
        painter_transform = transform * QTransform.fromTranslate(-final_bounds.x(), - final_bounds.y())
        assert map_rect_precise(source_bounds, painter_transform).toAlignedRect() == QRect(QPoint(), final_bounds.size())
        transform_image = create_transparent_image(final_bounds.size())
        painter = QPainter(transform_image)
        painter.setTransform(painter_transform)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(source_bounds, self.image_layer.image)
        painter.end()

        render = self.image_layer.render_to_new_image(transform=transform)
        self.assert_images_equal(render, transform_image)

        # Results should be the same when the transform is applied through the layer instead of the render function
        self.image_layer.transform = transform
        render2 = self.image_layer.render_to_new_image()

        self.assert_images_equal(render2, transform_image)

    def test_render_with_transform_and_bounds(self) -> None:
        """Test rendering with both transformation and rendering bounds"""

        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        transform = (QTransform.fromTranslate(5, 10) * QTransform.fromScale(.5, 1)
                     * QTransform().rotate(50))
        inverse = transform.inverted()[0]
        image_bounds = QRect(50, 50, 100, 100)
        final_bounds = QRect(image_bounds)
        source_bounds = map_rect_precise(final_bounds, inverse).toAlignedRect().intersected(self.image_layer.bounds)

        expected_image = create_transparent_image(final_bounds.size())
        painter_transform = transform * QTransform.fromTranslate(-final_bounds.x(), -final_bounds.y())
        painter = QPainter(expected_image)
        painter.setTransform(painter_transform)

        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(source_bounds, self.image_layer.image, source_bounds)
        painter.end()

        render = self.image_layer.render_to_new_image(transform=transform, inner_bounds=image_bounds)
        self.assertEqual(render.size(), image_bounds.size())
        self.assert_images_equal(render, expected_image)

    def test_render_onto_base(self):
        """Test rendering onto a pre-existing base"""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        base_image = QImage(IMG_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        base_image.fill(Qt.GlobalColor.red)

        expected_image = base_image.copy()
        painter = QPainter(expected_image)
        painter.drawImage(0, 0, init_image)
        painter.end()

        self.image_layer.render(base_image=base_image)
        self.assert_images_equal(base_image, expected_image)

    def test_render_onto_base_with_bounds(self):
        """Test rendering onto a pre-existing base, with render bounds provided"""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        base_image = QImage(IMG_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        base_image.fill(Qt.GlobalColor.red)

        image_bounds = QRect(50, 50, 100, 100)

        expected_image = base_image.copy()
        painter = QPainter(expected_image)
        painter.drawImage(image_bounds, init_image, image_bounds)
        painter.end()

        self.image_layer.render(base_image=base_image, image_bounds=image_bounds)
        self.assert_images_equal(base_image, expected_image)

    def test_render_onto_base_with_transform_and_bounds(self):
        """Test rendering onto a pre-existing base, with render bounds provided"""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        base_image = QImage(IMG_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        base_image.fill(Qt.GlobalColor.red)
        image_bounds = QRect(50, 50, 100, 100)

        # Apply the transformation, then copy into the render bounds
        transform = QTransform.fromTranslate(5, 10) * QTransform.fromScale(2, 1.5)
        inverse = transform.inverted()[0]
        final_bounds = QRect(image_bounds)
        source_bounds = map_rect_precise(final_bounds, inverse).toAlignedRect().intersected(self.image_layer.bounds)

        transform_image = create_transparent_image(final_bounds.size())
        painter_transform = transform * QTransform.fromTranslate(-final_bounds.x(), -final_bounds.y())

        painter = QPainter(transform_image)

        painter.setTransform(painter_transform)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        painter.drawImage(source_bounds, self.image_layer.image, source_bounds)
        painter.end()

        expected_image = base_image.copy()
        painter = QPainter(expected_image)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(image_bounds, transform_image)
        painter.end()

        # Confirm that the rendered layer matches:
        self.image_layer.render(base_image=base_image, transform=transform, image_bounds=image_bounds)
        self.assert_images_equal(base_image, expected_image)

    def test_render_onto_base_with_transform_and_bounds_masked(self):
        """Test rendering onto a pre-existing base, with render bounds provided, and with a transformation that will
        need to be masked internally to conform to the bounds."""
        init_image = QImage(INIT_IMAGE).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image_layer.image = init_image
        # self.image_layer.composition_mode = CompositeMode.LUMINOSITY
        base_image = QImage(IMG_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        base_image.fill(Qt.GlobalColor.red)

        image_bounds = QRect(50, 50, 100, 100)

        transform = (QTransform.fromTranslate(5, 10) * QTransform.fromScale(2, 1.5)
                     * QTransform().rotate(50))
        inverse = transform.inverted()[0]
        final_bounds = QRect(image_bounds)
        source_bounds = map_rect_precise(final_bounds, inverse).toAlignedRect().intersected(self.image_layer.bounds)

        transform_image = create_transparent_image(final_bounds.size())
        painter_transform = transform * QTransform.fromTranslate(-final_bounds.x(), -final_bounds.y())

        painter = QPainter(transform_image)

        painter.setTransform(painter_transform)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        clip_path = QPainterPath()
        clip_path.addPolygon(QPolygonF(source_bounds.toRectF()))
        painter.setClipPath(clip_path)

        painter.drawImage(source_bounds, self.image_layer.image, source_bounds)
        painter.end()

        expected_image = base_image.copy()
        painter = QPainter(expected_image)
        painter.drawImage(image_bounds, transform_image)
        painter.end()

        self.image_layer.render(base_image=base_image, transform=transform, image_bounds=image_bounds)
        self.assert_images_equal(base_image, expected_image)


class ImageLayerUndoSizeTest(IntraPaintTestCase):
    """Tests the memory ImageLayer's whole-image undo steps report to the undo memory limit."""

    def test_image_change_counts_both_snapshots(self) -> None:
        """Replacing the image holds the old and new image while done and while undone."""
        self.undo_stack.clear()
        layer = ImageLayer(IMG_SIZE, LAYER_NAME, self.undo_stack)
        image_bytes = layer.get_qimage().sizeInBytes()
        layer.image = create_transparent_image(IMG_SIZE)
        self.assertEqual(self.undo_stack.history_bytes(), 2 * image_bytes)
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), 2 * image_bytes)

    def test_repeated_edits_stay_under_limit(self) -> None:
        """Repeated whole-layer edits keep history under the memory limit, and undo stops at the oldest kept step."""
        self.app_config.set(AppConfig.UNDO_MEMORY_LIMIT, 64)
        self.undo_stack.clear()
        size = QSize(2048, 2048)  # 16 MB per image, shared with the next step.
        layer = ImageLayer(size, LAYER_NAME, self.undo_stack)
        for value in range(1, 7):
            image = create_transparent_image(size)
            image.fill(QColor(value, 0, 0))
            layer.image = image
            self.assertLessEqual(self.undo_stack.history_bytes(), 64 * 1024 * 1024)
        self.assertEqual(self.undo_stack.undo_count(), 3)
        for _ in range(5):
            self.undo_stack.undo()
        self.assertEqual(layer.get_qimage().pixelColor(0, 0).red(), 3)

    def _solid_image(self, red: int) -> QImage:
        image = create_transparent_image(IMG_SIZE)
        image.fill(QColor(red, 0, 0))
        return image

    def _red(self, layer: ImageLayer) -> int:
        return layer.get_qimage().pixelColor(0, 0).red()

    def test_consecutive_steps_share_images(self) -> None:
        """Whole-image steps hold one buffer per distinct image, also after undo, redo and reads of the layer."""
        layer = ImageLayer(self._solid_image(0), LAYER_NAME, self.undo_stack)
        self.undo_stack.clear()
        image_bytes = layer.get_qimage().sizeInBytes()
        steps = 5
        for red in range(1, steps + 1):
            layer.image = self._solid_image(red)
            image_content_bounds(layer.get_qimage())
            self.assertFalse(image_is_fully_transparent(layer.get_qimage()))
        self.assertEqual(self.undo_stack.history_bytes(), (steps + 1) * image_bytes)
        for red in range(steps - 1, -1, -1):
            self.undo_stack.undo()
            self.assertEqual(red, self._red(layer))
            image_content_bounds(layer.get_qimage())
        for red in range(1, steps + 1):
            self.undo_stack.redo()
            self.assertEqual(red, self._red(layer))
        # The live layer is back to sharing the last step's image, so the next step adds one buffer:
        layer.image = self._solid_image(steps + 1)
        self.assertEqual(self.undo_stack.history_bytes(), (steps + 2) * image_bytes)

    def test_other_whole_image_steps_share_images(self) -> None:
        """Changing the bounds and cropping share the previous step's image too."""
        layer = ImageLayer(self._solid_image(0), LAYER_NAME, self.undo_stack)
        self.undo_stack.clear()
        layer.image = self._solid_image(1)
        before = self.undo_stack.history_bytes()
        layer.adjust_local_bounds(QRect(0, 0, 100, 100))
        self.assertEqual(self.undo_stack.history_bytes(), before + 100 * 100 * 4)
        layer.crop_to_bounds(QRect(0, 0, 50, 50))
        self.assertEqual(self.undo_stack.history_bytes(), before + 100 * 100 * 4 + 50 * 50 * 4)

    def test_painting_leaves_history_unchanged(self) -> None:
        """Writing to a layer that shares its image with history, by painter or by numpy view, changes only the
        layer."""
        layer = ImageLayer(self._solid_image(0), LAYER_NAME, self.undo_stack)
        layer.image = self._solid_image(1)
        with layer.borrow_image() as image:
            assert image is not None
            painter = QPainter(image)
            painter.fillRect(image.rect(), QColor(2, 0, 0))
            painter.end()
        layer.image = self._solid_image(3)
        with layer.borrow_image() as image:
            assert image is not None
            image_data_as_numpy_8bit(image)[:] = 255
        for red in (3, 2, 1, 0):
            self.undo_stack.undo()
            self.assertEqual(red, self._red(layer))
        for red in (1, 2, 3, 255):
            self.undo_stack.redo()
            self.assertEqual(red, self._red(layer))

    def test_editing_an_assigned_image_changes_nothing(self) -> None:
        """Writing to an image after assigning it to a layer changes neither the layer nor what redo restores."""
        layer = ImageLayer(self._solid_image(0), LAYER_NAME, self.undo_stack)
        image = self._solid_image(1)
        layer.image = image
        image.fill(QColor(9, 0, 0))
        self.assertEqual(1, self._red(layer))
        self.undo_stack.undo()
        self.undo_stack.redo()
        self.assertEqual(1, self._red(layer))

    def test_image_property_is_independent(self) -> None:
        """The image property shares data with the layer until written, and writing it leaves the layer unchanged."""
        layer = ImageLayer(self._solid_image(1), LAYER_NAME, self.undo_stack)
        image = layer.image
        self.assertEqual(held_buffers(layer), held_buffers(image))
        image.fill(QColor(9, 0, 0))
        self.assertEqual(1, self._red(layer))

    def test_converted_image_is_shared_with_redo(self) -> None:
        """An image in another format is converted once, and the layer and redo share the result."""
        layer = ImageLayer(self._solid_image(0), LAYER_NAME, self.undo_stack)
        self.undo_stack.clear()
        layer.image = self._solid_image(1).convertToFormat(QImage.Format.Format_ARGB32)
        layer.image = self._solid_image(2)
        self.assertEqual(self.undo_stack.history_bytes(), 3 * layer.get_qimage().sizeInBytes())
