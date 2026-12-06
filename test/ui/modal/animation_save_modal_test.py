"""Tests AnimationSaveModal."""
from unittest.mock import patch

from intrapaint.config.cache import Cache
from intrapaint.ui.modal.animation_save_modal import AnimationSaveModal
from intrapaint.util.visual.image_format_utils import AnimationSaveOptions
from test.base_test_case import IntraPaintTestCase


class AnimationSaveModalTest(IntraPaintTestCase):
    """Tests AnimationSaveModal."""

    def _confirmed_result(self, modal: AnimationSaveModal) -> tuple[bool, AnimationSaveOptions | None]:
        with patch.object(AnimationSaveModal, 'exec', lambda _: modal._confirm()):
            return modal.show_animation_save_modal()

    def test_confirm_returns_remembered_values(self) -> None:
        """Confirming returns the Cache values, with a loop count of 0 when looping forever."""
        self.cache.set(Cache.ANIMATION_SAVE_AS_ANIMATION, True)
        self.cache.set(Cache.ANIMATION_FRAME_DURATION, 120)
        self.cache.set(Cache.ANIMATION_LOOP_FOREVER, False)
        self.cache.set(Cache.ANIMATION_LOOP_COUNT, 4)
        modal = AnimationSaveModal(self.cache)
        self.assertEqual(self._confirmed_result(modal), (True, AnimationSaveOptions(120, 4)))
        self.cache.set(Cache.ANIMATION_LOOP_FOREVER, True)
        self.assertEqual(self._confirmed_result(AnimationSaveModal(self.cache)), (True, AnimationSaveOptions(120, 0)))

    def test_flattened_and_cancel(self) -> None:
        """Unchecking the animation mode returns no options, and canceling reports that it wasn't confirmed."""
        self.cache.set(Cache.ANIMATION_SAVE_AS_ANIMATION, False)
        self.assertEqual(self._confirmed_result(AnimationSaveModal(self.cache)), (True, None))
        with patch.object(AnimationSaveModal, 'exec', lambda _: None):
            self.assertEqual(AnimationSaveModal(self.cache).show_animation_save_modal(), (False, None))

    def test_flattened_unavailable(self) -> None:
        """A format that only saves animations keeps the animation mode on and locked."""
        self.cache.set(Cache.ANIMATION_SAVE_AS_ANIMATION, False)
        modal = AnimationSaveModal(self.cache, allow_flattened=False)
        self.assertFalse(modal._mode_checkbox.isEnabled())
        self.assertEqual(self._confirmed_result(modal), (True, AnimationSaveOptions(self.cache.get(
            Cache.ANIMATION_FRAME_DURATION), 0)))
