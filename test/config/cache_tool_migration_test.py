"""Tests that the cache migrates saved tool labels to language-independent activation keys."""
import json
import os
import tempfile

from intrapaint.config.cache import Cache
from intrapaint.config.generated_keys import KeyConfigKeys
from test.base_test_case import IntraPaintTestCase


class CacheToolMigrationTest(IntraPaintTestCase):
    """Saved English tool labels load as activation keys."""

    def test_labels_become_activation_keys(self) -> None:
        """Version 1 files saved translated labels, which load as keys. Unknown labels are dropped."""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, 'cache.json')
            with open(path, 'w', encoding='utf-8') as file:
                json.dump({'config_version': 1, Cache.LAST_ACTIVE_TOOL: 'Magic wand',
                           Cache.RECENT_TOOLS: ['Text', '画笔', 'Brush']}, file)
            cache = Cache.create(path)
            try:
                self.assertEqual(cache.get(Cache.LAST_ACTIVE_TOOL), KeyConfigKeys.SELECTION_FILL_TOOL_KEY)
                self.assertEqual(cache.get(Cache.RECENT_TOOLS),
                                 [KeyConfigKeys.TEXT_TOOL_KEY, KeyConfigKeys.BRUSH_TOOL_KEY])
            finally:
                cache.close()
