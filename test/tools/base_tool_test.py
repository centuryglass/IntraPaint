"""Tests the input hint text BaseTool builds from configured modifier keys."""
from intrapaint.config.key_config import KeyConfig
from intrapaint.tools.base_tool import BaseTool, FIXED_ASPECT_HINT
from test.base_test_case import IntraPaintTestCase


class ModifierHintTest(IntraPaintTestCase):
    """Checks how modifier_hint draws configured modifiers."""

    def test_one_keycap_per_binding(self) -> None:
        """A binding gets one keycap image, however many modifiers it holds."""
        self.key_config.set(KeyConfig.FIXED_ASPECT_MODIFIER, 'Ctrl+Shift')
        self.assertEqual(BaseTool.modifier_hint(self.key_config, KeyConfig.FIXED_ASPECT_MODIFIER,
                                                FIXED_ASPECT_HINT).count('<img'), 1)
        self.key_config.set(KeyConfig.FIXED_ASPECT_MODIFIER, 'Alt')
        self.assertEqual(BaseTool.modifier_hint(self.key_config, KeyConfig.FIXED_ASPECT_MODIFIER,
                                                FIXED_ASPECT_HINT).count('<img'), 1)
