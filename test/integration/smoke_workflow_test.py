"""Runs the core inpainting loop once with the mock generator, to show that `AppHarness` drives a whole workflow."""
import os

from PySide6.QtCore import QRect

from intrapaint.config.cache import Cache
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from test.base_test_case import IntraPaintTestCase, TEST_IMAGE_DIR, TEST_RESOURCE_DIR
from test.image.layers.image_stack_state import select_rect
from test.integration.app_harness import AppHarness

SNAPSHOT_DIR = os.path.join(TEST_RESOURCE_DIR, 'integration_snapshots')
SOURCE_IMAGE = os.path.join(TEST_IMAGE_DIR, 'source.png')
SELECTED_AREA = QRect(200, 120, 96, 96)
CHOSEN_OPTION = 1


class SmokeWorkflowTest(IntraPaintTestCase):
    """Opens an image, selects, generates, chooses an option and undoes it, in mock mode."""

    def setUp(self) -> None:
        super().setUp()
        self.harness = AppHarness(self)

    def test_generate_choose_and_undo(self) -> None:
        """A chosen option changes the image, and one undo restores the image and the document state."""
        harness = self.harness
        harness.open_image(SOURCE_IMAGE)
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        select_rect(harness.image_stack, SELECTED_AREA)
        harness.settle()
        before_state = harness.state_snapshot()
        before_image = harness.rendered_image()

        harness.generate()
        session = harness.generation_session
        self.assertFalse(session.generating)
        self.assertFalse(session.failed)
        batch = session.current
        self.assertNotIn(batch.loading_image, batch.option_images)

        harness.choose_option(CHOSEN_OPTION)
        self.assertFalse(self.window_shows_selector())
        self.assertNotEqual(harness.rendered_image(), before_image)
        self.assert_json_matches_snapshot(harness.state_snapshot(),
                                          os.path.join(SNAPSHOT_DIR, 'smoke_option_chosen.json'))

        harness.image_stack.undo_stack.undo()
        harness.settle()
        self.assertEqual(harness.rendered_image(), before_image)
        after_undo = harness.state_snapshot()
        self.assertEqual(after_undo['redo_count'], before_state['redo_count'] + 1)
        after_undo['redo_count'] = before_state['redo_count']
        self.assertEqual(after_undo, before_state)

    def window_shows_selector(self) -> bool:
        """Whether the generated image selection view is showing."""
        return self.harness.window.is_image_selector_visible()
