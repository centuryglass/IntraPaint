"""Tests `backend_rows.list_rows`: which rows the backend window lists, and in which order."""
import sys
from typing import Optional
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_LABELS, KIND_WEBUI, LOCAL_DEFAULT_ID_PREFIX, \
    BackendTarget, SavedBackend
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.ui.window.generator_setup.backend_rows import ListRow, list_rows
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

COMFYUI_DEFAULT = f'{LOCAL_DEFAULT_ID_PREFIX}{KIND_COMFYUI}'
WEBUI_DEFAULT = f'{LOCAL_DEFAULT_ID_PREFIX}{KIND_WEBUI}'


class ListRowsTest(IntraPaintTestCase):
    """The row list, without a window."""

    def setUp(self) -> None:
        super().setUp()
        self.statuses: dict[str, BackendStatus] = {}
        self.other = [ListRow('other:0', 'Legacy', generator=MagicMock(spec=ImageGenerator))]

    def _status(self, key: str) -> Optional[BackendStatus]:
        return self.statuses.get(key)

    def test_saved_entries_then_local_defaults_then_other(self) -> None:
        """Saved entries keep their order, then local default rows follow, then the Other rows."""
        first = SavedBackend.create(KIND_WEBUI, 'http://box:7861')
        second = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        self.statuses[COMFYUI_DEFAULT] = BackendStatus(BackendState.REACHABLE)
        rows = list_rows([first, second], self.other, (), self._status)
        self.assertEqual(list(rows), [first.id, second.id, COMFYUI_DEFAULT, 'other:0'])
        self.assertIs(rows[first.id].entry, first)
        self.assertEqual(rows[first.id].badge, KIND_LABELS[KIND_WEBUI])

    def test_local_default_rows_show_while_answering_or_kept(self) -> None:
        """A local default row shows while its server answers, or while its key is kept, such as the in-use row's."""
        cases = [
            ({}, (), []),
            ({COMFYUI_DEFAULT: BackendStatus(BackendState.UNREACHABLE, 'refused')}, (), []),
            ({COMFYUI_DEFAULT: BackendStatus(BackendState.LOGIN_REQUIRED)}, (), [COMFYUI_DEFAULT]),
            ({}, (WEBUI_DEFAULT, ''), [WEBUI_DEFAULT]),
            ({WEBUI_DEFAULT: BackendStatus(BackendState.REACHABLE)}, (COMFYUI_DEFAULT,),
             [COMFYUI_DEFAULT, WEBUI_DEFAULT]),
        ]
        for statuses, kept, expected in cases:
            with self.subTest(statuses=statuses, kept=kept):
                self.statuses = statuses
                self.assertEqual(list(list_rows([], [], kept, self._status)), expected)

    def test_saved_local_default_hides_its_row(self) -> None:
        """A saved entry at a kind's local default address stands for that kind's local default row."""
        entry = SavedBackend.create(KIND_COMFYUI, BackendTarget.local_default(KIND_COMFYUI).url)
        self.statuses[COMFYUI_DEFAULT] = BackendStatus(BackendState.REACHABLE)
        self.assertEqual(list(list_rows([entry], [], (COMFYUI_DEFAULT,), self._status)), [entry.id])
