"""Tests that every canvas geometry operation and every load reaches each registered CanvasFollower, inside the
operation's undo action, using a fake follower that tracks one image-space rectangle."""
from typing import Callable, Optional

from PIL import Image
from PySide6.QtCore import QPoint, QRect, QRectF, QSize
from PySide6.QtGui import QImage, QTransform

from intrapaint.image.layers import canvas_ops
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_resize_mode import LayerResizeMode
from intrapaint.util.visual.geometry_utils import map_rect_precise
from test.image.layers.image_stack_state import CANVAS_SIZE, ImageStackOpTestCase

TRACKED_RECT = QRectF(3, 2, 10, 6)
WIDTH, HEIGHT = CANVAS_SIZE.width(), CANVAS_SIZE.height()


class FakeFollower:
    """Follows the canvas with one rectangle, and records the bounds and sizes it was given."""

    def __init__(self) -> None:
        self.rect: Optional[QRectF] = QRectF(TRACKED_RECT)
        self.last_bounds: Optional[QRect] = None
        self.reset_sizes: list[QSize] = []

    def save_canvas_state(self) -> object:
        """Returns the tracked rectangle."""
        return None if self.rect is None else QRectF(self.rect)

    def restore_canvas_state(self, state: object) -> None:
        """Restores the tracked rectangle."""
        assert state is None or isinstance(state, QRectF)
        self.rect = state

    def canvas_transformed(self, transform: QTransform, new_bounds: QRect) -> None:
        """Maps the tracked rectangle through the transformation."""
        assert self.rect is not None
        self.rect = map_rect_precise(self.rect, transform)
        self.last_bounds = QRect(new_bounds)

    def canvas_reset(self, new_size: QSize) -> None:
        """Drops the tracked rectangle."""
        self.rect = None
        self.reset_sizes.append(QSize(new_size))


class CanvasFollowerTest(ImageStackOpTestCase):
    """Runs each geometry operation with a fake follower registered after the built-in ones."""

    def setUp(self) -> None:
        super().setUp()
        self.add_layer('layer', 1)
        self.follower = FakeFollower()
        self.image_stack.add_canvas_follower(self.follower)
        self.undo_stack.clear()

    def _check(self, operation: Callable[[], None], transform: QTransform, new_size: QSize) -> None:
        """Runs operation as one undo step, and checks the follower against transform under undo and redo."""
        expected = map_rect_precise(TRACKED_RECT, transform)
        operation()
        self.assertEqual(1, self.undo_stack.undo_count())
        for cycle in range(2):
            self.assertEqual(expected, self.follower.rect, f'cycle {cycle}')
            self.assertEqual(QRect(QPoint(), new_size), self.follower.last_bounds)
            self.undo_stack.undo()
            self.assertEqual(TRACKED_RECT, self.follower.rect, f'undo {cycle}')
            self.undo_stack.redo()

    def test_resize_canvas(self) -> None:
        """Resizing the canvas translates followers by the content offset."""
        size = QSize(40, 30)
        self._check(lambda: canvas_ops.resize_canvas(self.image_stack, size, 4, 2, LayerResizeMode.RESIZE_ALL),
                    QTransform.fromTranslate(4, 2), size)

    def test_crop_to_bounds(self) -> None:
        """Cropping translates followers so the crop's corner becomes the origin."""
        crop = QRect(6, 4, 16, 12)
        self._check(lambda: canvas_ops.crop_image_stack_to_bounds(self.image_stack, crop),
                    QTransform.fromTranslate(-6, -4), crop.size())

    def test_flip(self) -> None:
        """Flips mirror followers across the canvas."""
        with self.subTest('horizontal'):
            self._check(lambda: canvas_ops.flip_image(self.image_stack, True),
                        QTransform(-1, 0, 0, 1, WIDTH, 0), CANVAS_SIZE)
        self.undo_stack.undo()
        self.undo_stack.clear()
        with self.subTest('vertical'):
            self._check(lambda: canvas_ops.flip_image(self.image_stack, False),
                        QTransform(1, 0, 0, -1, 0, HEIGHT), CANVAS_SIZE)

    def test_rotate(self) -> None:
        """Rotations turn followers with the canvas, and swap its size for quarter turns."""
        turned = QSize(HEIGHT, WIDTH)
        for degrees, transform, size in ((90, QTransform(0, 1, -1, 0, HEIGHT, 0), turned),
                                         (180, QTransform(-1, 0, 0, -1, WIDTH, HEIGHT), CANVAS_SIZE),
                                         (270, QTransform(0, -1, 1, 0, 0, WIDTH), turned)):
            with self.subTest(degrees=degrees):
                self._check(lambda d=degrees: canvas_ops.rotate_image(self.image_stack, d), transform, size)
            self.undo_stack.undo()
            self.undo_stack.clear()

    def test_scale(self) -> None:
        """Scaling the image scales followers, with and without a resampling mode for image layers."""
        size = QSize(WIDTH * 2, HEIGHT // 2)
        transform = QTransform.fromScale(2, 0.5)
        for mode in (None, Image.Resampling.LANCZOS):
            with self.subTest(mode=mode):
                self._check(lambda m=mode: canvas_ops.scale_all_layers(self.image_stack, size.width(),
                                                                       size.height(), m), transform, size)
            self.undo_stack.undo()
            self.undo_stack.clear()

    def test_load_resets_followers(self) -> None:
        """Loading an image or a layer stack resets followers for the new size."""
        image = QImage(QSize(20, 10), QImage.Format.Format_ARGB32_Premultiplied)
        self.image_stack.load_image(image)
        self.assertIsNone(self.follower.rect)
        self.image_stack.load_layer_stack(LayerGroup('loaded', self.undo_stack), QSize(12, 8))
        self.assertEqual([QSize(20, 10), QSize(12, 8)], self.follower.reset_sizes)

    def test_removed_follower_stops_following(self) -> None:
        """A removed follower is left alone by later geometry changes."""
        self.image_stack.remove_canvas_follower(self.follower)
        canvas_ops.flip_image(self.image_stack, True)
        self.assertEqual(TRACKED_RECT, self.follower.rect)
        self.assertNotIn(self.follower, self.image_stack.canvas_followers)
