"""Tests the saved gradient list in gradient_controller."""
from PySide6.QtGui import QColor

from intrapaint.config.application_config import AppConfig
from intrapaint.controller import gradient_controller
from intrapaint.controller.gradient_controller import MAX_SAVED_GRADIENTS
from intrapaint.util.visual.gradient import Gradient, GradientKind
from test.base_test_case import IntraPaintTestCase


def _fixed(angle: float) -> Gradient:
    """Returns a gradient with fixed stops, told apart from the others by its angle."""
    return Gradient(stops=((0.0, QColor(255, 0, 0)), (1.0, QColor(0, 0, 255))), follows_color_pair=False, angle=angle)


def _angles(app_config: AppConfig) -> list[float]:
    return [gradient.angle for gradient in gradient_controller.saved_gradients(app_config)]


class SavedGradientsTest(IntraPaintTestCase):
    """Tests saving, ordering and removing gradients through AppConfig.SAVED_GRADIENTS."""

    def setUp(self) -> None:
        super().setUp()
        self.app_config.set(AppConfig.SAVED_GRADIENTS, [])

    def test_save_appends_once(self) -> None:
        """Saving adds a gradient to the end as its serialized string, and saving it again changes nothing."""
        self.assertTrue(gradient_controller.save_gradient(self.app_config, _fixed(10)))
        self.assertTrue(gradient_controller.save_gradient(self.app_config, _fixed(20)))
        self.assertFalse(gradient_controller.save_gradient(self.app_config, _fixed(10)))
        self.assertEqual(self.app_config.get(AppConfig.SAVED_GRADIENTS), [_fixed(10).serialize(),
                                                                         _fixed(20).serialize()])
        self.assertEqual(gradient_controller.saved_gradient_index(self.app_config, _fixed(20)), 1)
        self.assertEqual(gradient_controller.saved_gradient_index(self.app_config, _fixed(30)), -1)

    def test_color_pair_gradient_stays_distinct(self) -> None:
        """A gradient following the color pair loads still following it, and differs from its colors fixed."""
        follows = Gradient(GradientKind.RADIAL)
        gradient_controller.save_gradient(self.app_config, follows)
        frozen = follows.frozen(QColor(1, 2, 3), QColor(4, 5, 6))
        self.assertEqual(gradient_controller.saved_gradient_index(self.app_config, frozen), -1)
        self.assertTrue(gradient_controller.save_gradient(self.app_config, frozen))
        loaded = gradient_controller.saved_gradients(self.app_config)
        self.assertEqual(loaded, [follows, frozen])
        self.assertTrue(loaded[0].follows_color_pair)

    def test_insert_moves_and_places(self) -> None:
        """Inserting puts a new gradient before an index, and moves one already saved."""
        for angle in (1, 2, 3):
            gradient_controller.save_gradient(self.app_config, _fixed(angle))
        gradient_controller.insert_saved_gradient(self.app_config, _fixed(9), 1)
        self.assertEqual(_angles(self.app_config), [1, 9, 2, 3])
        gradient_controller.insert_saved_gradient(self.app_config, _fixed(1), 4)
        self.assertEqual(_angles(self.app_config), [9, 2, 3, 1])
        gradient_controller.insert_saved_gradient(self.app_config, _fixed(3), 0)
        self.assertEqual(_angles(self.app_config), [3, 9, 2, 1])

    def test_remove(self) -> None:
        """Removing drops the gradient at an index, and ignores an index out of range."""
        for angle in (1, 2, 3):
            gradient_controller.save_gradient(self.app_config, _fixed(angle))
        gradient_controller.remove_saved_gradient(self.app_config, 1)
        gradient_controller.remove_saved_gradient(self.app_config, 5)
        self.assertEqual(_angles(self.app_config), [1, 3])

    def test_cap(self) -> None:
        """A full list refuses new gradients, but still reorders saved ones."""
        for angle in range(MAX_SAVED_GRADIENTS):
            self.assertTrue(gradient_controller.save_gradient(self.app_config, _fixed(angle)))
        self.assertTrue(gradient_controller.saved_gradients_full(self.app_config))
        self.assertFalse(gradient_controller.save_gradient(self.app_config, _fixed(-1)))
        self.assertFalse(gradient_controller.insert_saved_gradient(self.app_config, _fixed(-1), 0))
        self.assertTrue(gradient_controller.insert_saved_gradient(self.app_config, _fixed(5), 0))
        self.assertEqual(_angles(self.app_config)[:2], [5, 0])
        self.assertEqual(len(self.app_config.get(AppConfig.SAVED_GRADIENTS)), MAX_SAVED_GRADIENTS)

    def test_unreadable_and_extra_entries_are_skipped(self) -> None:
        """Unreadable entries and entries past the cap are skipped without raising, and the next change drops
        them."""
        stored = ['not json', _fixed(1).serialize(), '', 7, _fixed(2).serialize()]
        stored += [_fixed(100 + index).serialize() for index in range(MAX_SAVED_GRADIENTS)]
        self.app_config.set(AppConfig.SAVED_GRADIENTS, stored)
        self.assertEqual(self.app_config.get(AppConfig.SAVED_GRADIENTS), stored)
        gradients = gradient_controller.saved_gradients(self.app_config)
        self.assertEqual(len(gradients), MAX_SAVED_GRADIENTS)
        self.assertEqual([gradient.angle for gradient in gradients[:3]], [1, 2, 100])
        gradient_controller.remove_saved_gradient(self.app_config, 0)
        self.assertEqual(len(self.app_config.get(AppConfig.SAVED_GRADIENTS)), MAX_SAVED_GRADIENTS - 1)
        self.assertEqual(self.app_config.get(AppConfig.SAVED_GRADIENTS)[0], _fixed(2).serialize())
