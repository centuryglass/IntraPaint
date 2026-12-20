"""Tests SettingsModal and the controls it chooses for config values."""
from unittest.mock import patch

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QKeySequenceEdit, QStyle, QToolButton, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.key_config import DIGIT_KEY_USE, KeyConfig
from intrapaint.ui.input_fields.setting_fields import ColorSettingField, DirectorySettingField, KeybindingField, \
    ModifierSettingField, OptionSegmentsField, SizeSettingField, ADD_KEY_TOOLTIP, NO_KEY_TEXT, \
    RESERVED_KEY_NOTICE, UNRECORDABLE_KEY_NOTICE, is_recordable_key
from intrapaint.ui.modal.settings_modal import HINT_HEIGHT_LINES, HINT_WIDTH_CHARS, SettingsModal, _Row
from test.base_test_case import IntraPaintTestCase, press_key, release_held_input


def _press(recorder: QKeySequenceEdit, key: Qt.Key,
           modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> None:
    """Sends a key press and release to a key recorder, as a focused recorder receives them."""
    for event_type in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(recorder, QKeyEvent(event_type, key, modifiers))


def _press_with_shift(recorder: QKeySequenceEdit, key: Qt.Key) -> None:
    """Sends a key recorder Shift, then a key with Shift held, as typing the combination does, then releases Shift.

    A release sent to a widget leaves the application's modifier state set, so `release_held_input` clears it.
    """
    QApplication.sendEvent(recorder, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift,
                                               Qt.KeyboardModifier.ShiftModifier))
    _press(recorder, key, Qt.KeyboardModifier.ShiftModifier)
    release_held_input()


def _lose_focus(recorder: QKeySequenceEdit) -> None:
    """Sends a key recorder the focus-out event that tabbing away from it sends."""
    QApplication.sendEvent(recorder, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))


class SettingsModalTest(IntraPaintTestCase):
    """Tests categories, search, control types, restoring defaults and saving."""

    def setUp(self) -> None:
        super().setUp()
        self.parent = QWidget()
        self.modal = SettingsModal(self.parent, self.app_config, self.cache, self.key_config)
        self.config = self.app_config
        self.modal.load_from_config(self.config)

    def tearDown(self) -> None:
        self.modal.deleteLater()
        self.parent.deleteLater()
        super().tearDown()

    def test_size_hint_follows_font(self) -> None:
        """The size hint is a fixed number of characters and lines in the window's font, and fits the content."""
        metrics = self.modal.fontMetrics()
        hint = self.modal.sizeHint()
        self.assertEqual(hint.height(), max(metrics.height() * HINT_HEIGHT_LINES,
                                            super(SettingsModal, self.modal).sizeHint().height()))
        self.assertGreaterEqual(hint.width(), metrics.averageCharWidth() * HINT_WIDTH_CHARS)
        self.assertTrue(hint.expandedTo(super(SettingsModal, self.modal).sizeHint()) == hint)

    def test_size_hint_fits_widest_page(self) -> None:
        """At its size hint, every page has room for its content and a vertical scroll bar, however wide it is."""
        page = self.modal._pages['Interface']  # pylint: disable=protected-access
        wide = QWidget()
        wide.setMinimumWidth(self.modal.fontMetrics().height() * 60)
        page.layout.insertWidget(0, wide)
        self.modal.resize(self.modal.sizeHint())
        self.modal.layout().activate()
        stack_width = self.modal._stack.width()  # pylint: disable=protected-access
        for name, page in self.modal._pages.items():  # pylint: disable=protected-access
            scroll_bar = page.scroll.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None,
                                                         page.scroll.verticalScrollBar())
            self.assertGreaterEqual(stack_width, page.scroll.widget().sizeHint().width() + scroll_bar, name)

    def test_categories_match_config(self) -> None:
        """Every config category with a control gets a sidebar entry, in definition order."""
        categories = self.modal.categories()
        self.assertIn('Interface', categories)
        self.assertIn('Alerts', categories)
        self.assertEqual(len(categories), len(set(categories)))

    def test_control_types(self) -> None:
        """Colors, paths, options and sizes get their dedicated controls."""
        inputs = self.modal._inputs  # pylint: disable=protected-access
        self.assertIsInstance(inputs[AppConfig.SELECTION_COLOR], ColorSettingField)
        self.assertFalse(inputs[AppConfig.SELECTION_COLOR].is_theme_default())
        ruler = inputs[AppConfig.RULER_GENERATION_AREA_COLOR]
        self.assertIsInstance(ruler, ColorSettingField)
        self.assertTrue(ruler.is_theme_default())
        self.assertIsInstance(inputs[AppConfig.ADDED_FONT_DIR], DirectorySettingField)
        self.assertIsInstance(inputs[AppConfig.ALWAYS_INIT_METADATA_ON_SAVE], OptionSegmentsField)
        self.assertIsInstance(inputs[AppConfig.MAX_IMAGE_SIZE], SizeSettingField)

    def test_metadata_options_show_labels(self) -> None:
        """The metadata options show Ask / Always / Never but store the raw option values."""
        control = self.modal._inputs[AppConfig.ALWAYS_INIT_METADATA_ON_SAVE]  # pylint: disable=protected-access
        assert isinstance(control, OptionSegmentsField)
        self.assertEqual([segment.label for segment in control.segments], ['Ask', 'Always', 'Never'])
        self.assertEqual([segment.value for segment in control.segments], ['always_ask', 'confirm', 'cancel'])

    def test_ask_first_options_show_labels(self) -> None:
        """Every setting with an `always_ask` option shows labeled segments, not its raw option values."""
        inputs = self.modal._inputs  # pylint: disable=protected-access
        for key in self.app_config.get_keys():
            try:
                options = self.app_config.get_options(key)
            except RuntimeError:
                continue
            if 'always_ask' not in options:
                continue
            with self.subTest(key=key):
                self.assertIsInstance(inputs[key], OptionSegmentsField)
        panel_removal = inputs[AppConfig.CONFIRM_PANEL_REMOVAL]
        assert isinstance(panel_removal, OptionSegmentsField)
        self.assertEqual({segment.value: segment.label for segment in panel_removal.segments},
                         {'always_ask': 'Ask', 'confirm': 'Never'})

    def test_changes_collect_until_save(self) -> None:
        """Edits don't touch the config; Save emits them."""
        control = self.modal._inputs[AppConfig.SELECTION_COLOR]  # pylint: disable=protected-access
        assert isinstance(control, ColorSettingField)
        original = self.config.get(AppConfig.SELECTION_COLOR)
        control.setValue('#ff112233')
        self.assertEqual(self.config.get(AppConfig.SELECTION_COLOR), original)
        saved: list[dict] = []
        self.modal.changes_saved.connect(saved.append)
        self.modal._footer.confirm_button.click()  # pylint: disable=protected-access
        self.assertEqual(saved, [{AppConfig.SELECTION_COLOR: '#ff112233'}])

    def test_update_settings_clears_changes(self) -> None:
        """Refreshing the window from the config discards pending changes."""
        inputs = self.modal._inputs  # pylint: disable=protected-access
        control = inputs[AppConfig.ADDED_FONT_DIR]
        assert isinstance(control, DirectorySettingField)
        control.setValue('/tmp/fonts')
        self.modal.update_settings({AppConfig.ADDED_FONT_DIR: ''})
        self.assertEqual(control.value(), '')
        self.assertEqual(self.modal._changes, {})  # pylint: disable=protected-access

    def test_restore_defaults(self) -> None:
        """A section's Restore defaults button sets its controls back to the config defaults."""
        control = self.modal._inputs[AppConfig.ADDED_FONT_DIR]  # pylint: disable=protected-access
        assert isinstance(control, DirectorySettingField)
        control.setValue('/tmp/fonts')
        section = self.modal._pages['Files'].sections['Files']  # pylint: disable=protected-access
        assert section.restore_button is not None
        section.restore_button.click()
        self.assertEqual(control.value(), self.config.get_default(AppConfig.ADDED_FONT_DIR))

    def test_search_filters_rows_and_categories(self) -> None:
        """Search hides rows and categories without a match, and clearing it restores them."""
        self.modal._search.setText('font directory')  # pylint: disable=protected-access
        self.assertEqual(self.modal.categories().count('Files'), 1)
        sidebar = self.modal._sidebar  # pylint: disable=protected-access
        visible = [sidebar.item(i).text() for i in range(sidebar.count()) if not sidebar.item(i).isHidden()]
        self.assertEqual(visible, ['Files'])
        self.modal._search.setText('no such setting anywhere')  # pylint: disable=protected-access
        self.assertTrue(all(sidebar.item(i).isHidden() for i in range(sidebar.count())))
        self.modal._search.clear()  # pylint: disable=protected-access
        self.assertFalse(any(sidebar.item(i).isHidden() for i in range(sidebar.count())))

    def test_remove_category(self) -> None:
        """Removing a category removes its page, sidebar entry and inputs."""
        self.modal.remove_category(self.config, 'Alerts')
        self.assertNotIn('Alerts', self.modal.categories())
        self.assertNotIn(AppConfig.WARN_BEFORE_RGB_SAVE, self.modal._inputs)  # pylint: disable=protected-access

    def test_files_page_lists_settings_file(self) -> None:
        """The Files page lists the config file read-only."""
        rows = self.modal._pages['Files'].rows()  # pylint: disable=protected-access
        self.assertTrue(any(row.key == '' for row in rows))

    def test_keybindings_show_keycaps(self) -> None:
        """Key binding settings show a keycap per alternative binding, or a disabled placeholder when unbound."""
        self.modal.load_from_config(self.key_config)
        key = KeyConfig.DRAW_TOOL_KEY
        control = self.modal._inputs[key]  # pylint: disable=protected-access
        assert isinstance(control, KeybindingField)
        control.setValue(['Ctrl+Shift+Z'])
        self.assertEqual(control.badge_labels(), ['Ctrl+Shift+Z'])
        control.setValue(['Shift+S', 'K'])
        self.assertEqual(control.badge_labels(), ['Shift+S', 'K'])
        control.setValue([])
        self.assertEqual(control.badge_labels(), [NO_KEY_TEXT])

    def test_translated_keybindings_get_key_controls(self) -> None:
        """Key binding settings get key controls when the UI language translates their category names."""
        with patch.object(QApplication, 'translate', side_effect=lambda _context, text, *_args: f'[zh] {text}'):
            key_config = KeyConfig(None)
        self.assertEqual('[zh] Menu Shortcuts', key_config.get_category(KeyConfig.NEW_IMAGE_SHORTCUT))
        self.modal.load_from_config(key_config)
        inputs = self.modal._inputs  # pylint: disable=protected-access
        self.assertIsInstance(inputs[KeyConfig.NEW_IMAGE_SHORTCUT], KeybindingField)
        self.assertIsInstance(inputs[KeyConfig.DRAW_TOOL_KEY], KeybindingField)
        self.assertIsInstance(inputs[KeyConfig.LINE_MODIFIER], ModifierSettingField)

    def test_keybinding_field_round_trips_list_value(self) -> None:
        """The key recorder field keeps the stored text, one recorder per alternative, until a key is recorded."""
        field = KeybindingField()
        for bindings in ([], ['PgDown'], ['Shift+S', 'K'], ['Ctrl+J', 'Ctrl+Shift+C'], ['q'], [','], ['Ctrl+,', 'F5']):
            with self.subTest(bindings=bindings):
                field.setValue(bindings)
                self.assertEqual(bindings, field.value())
        field.setValue(['Shift+S', 'K'])
        self.assertEqual(2, len(field.recorders()))
        field.recorders()[1].setKeySequence(QKeySequence('Ctrl+P'))
        self.assertEqual(['Shift+S', 'Ctrl+P'], field.value())

    def test_keybinding_field_records_comma(self) -> None:
        """Pressing the comma key, with or without Ctrl, records it as one binding."""
        self.assertTrue(is_recordable_key(Qt.Key.Key_Comma))
        field = KeybindingField()
        field.setValue([])
        _press(field.recorders()[0], Qt.Key.Key_Comma)
        self.assertEqual([','], field.value())
        field.setValue([','])
        self.assertEqual(1, len(field.recorders()))
        self.assertEqual([','], field.badge_labels())
        field.setValue(['Ctrl+,'])
        self.assertEqual(['Ctrl+,'], field.value())

    def test_keybinding_field_add_and_remove(self) -> None:
        """The add button adds one empty recorder at most, and an emptied extra recorder goes away on losing focus."""
        field = KeybindingField()
        field.setValue(['A'])
        changes: list[list[str]] = []
        field.valueChanged.connect(changes.append)
        add_button = [b for b in field.findChildren(QToolButton) if b.toolTip() == ADD_KEY_TOOLTIP][0]
        add_button.click()
        add_button.click()
        self.assertEqual(2, len(field.recorders()))
        self.assertEqual(['A'], field.value())
        field.recorders()[1].setKeySequence(QKeySequence('B'))
        self.assertEqual(['A', 'B'], field.value())
        field.recorders()[0].clear()
        self.assertEqual(['B'], field.value())
        self.assertEqual(['B'], changes[-1])
        _lose_focus(field.recorders()[0])
        self.assertEqual(['B'], [recorder.keySequence().toString() for recorder in field.recorders()])
        field.recorders()[0].clear()
        _lose_focus(field.recorders()[0])
        self.assertEqual(1, len(field.recorders()), 'The only recorder stays when emptied')
        self.assertEqual(NO_KEY_TEXT, field.badge_labels()[0])

    def test_keybinding_field_skips_repeated_key(self) -> None:
        """A key already bound in the same field isn't recorded again, and saved repeats are dropped."""
        field = KeybindingField()
        field.setValue(['E'])
        field.add_binding()
        _press(field.recorders()[1], Qt.Key.Key_E)
        self.assertEqual(['E'], field.value())
        self.assertEqual('', field.recorders()[1].keySequence().toString())
        self.assertIn('"E"', field.problem_text())
        _press(field.recorders()[1], Qt.Key.Key_F)
        self.assertEqual(['E', 'F'], field.value())
        self.assertEqual('', field.problem_text())
        field.setValue(['E', 'e', 'F'])
        self.assertEqual(['E', 'F'], field.value())

    def test_recorder_records_keys_with_hotkey_bindings(self) -> None:
        """A focused key recorder records a key that has a `HotkeyFilter` binding, and the binding doesn't run."""
        ran: list[str] = []
        hotkeys = self.hotkey_filter
        hotkeys.register_config_keybinding('test_swap', lambda: ran.append('swap'), KeyConfig.SWAP_COLORS_SHORTCUT)
        hotkeys.register_held_key('test_pan', lambda held: ran.append('pan'), KeyConfig.PAN_VIEW_KEY)
        field = KeybindingField()
        field.setValue(['Q'])
        recorder = field.recorders()[0]
        field.show()
        with patch.object(QApplication, 'focusWidget', new=staticmethod(lambda: recorder)):
            press_key(self.hotkey_filter, recorder, Qt.Key.Key_X)
            press_key(self.hotkey_filter, recorder, Qt.Key.Key_Space)
        self.assertEqual([], ran)

    def test_keybinding_field_esc_cancels(self) -> None:
        """Esc leaves the recorder without changing or adding a binding."""
        field = KeybindingField()
        field.setValue(['E'])
        _press(field.recorders()[0], Qt.Key.Key_Escape)
        self.assertEqual(['E'], field.value())
        field.add_binding()
        _press(field.recorders()[1], Qt.Key.Key_Escape)
        _lose_focus(field.recorders()[1])
        self.assertEqual(['E'], field.value())
        self.assertEqual(1, len(field.recorders()))

    def test_keybinding_field_shift_esc_cancels(self) -> None:
        """Esc with a modifier held cancels too, restoring the binding that pressing the modifier cleared."""
        field = KeybindingField()
        field.setValue(['E'])
        _press_with_shift(field.recorders()[0], Qt.Key.Key_Escape)
        self.assertEqual(['E'], field.value())
        self.assertEqual('E', field.recorders()[0].keySequence().toString())

    def test_keybinding_field_refuses_reserved_keys(self) -> None:
        """Return, Enter and Shift+Tab are refused with a notice naming the key, and the binding stays."""
        field = KeybindingField()
        field.setValue(['E'])
        _press(field.recorders()[0], Qt.Key.Key_Return)
        self.assertEqual(['E'], field.value())
        self.assertIn(RESERVED_KEY_NOTICE.format(key='Return'), field.problem_text())
        _press(field.recorders()[0], Qt.Key.Key_Enter)
        self.assertEqual(['E'], field.value())
        self.assertIn(RESERVED_KEY_NOTICE.format(key='Enter'), field.problem_text())
        _press_with_shift(field.recorders()[0], Qt.Key.Key_Backtab)
        self.assertEqual(['E'], field.value())
        self.assertIn(RESERVED_KEY_NOTICE.format(key='Shift+Backtab'), field.problem_text())
        _press(field.recorders()[0], Qt.Key.Key_F)
        self.assertEqual(['F'], field.value())
        self.assertEqual('', field.problem_text())

    def test_keybinding_field_notes_keys_controls_use(self) -> None:
        """Recording a key some controls use first shows a note, and a loaded value doesn't."""
        field = KeybindingField()
        field.setValue(['3'])
        self.assertEqual('', field.problem_text())
        field.setValue(['E'])
        _press(field.recorders()[0], Qt.Key.Key_3)
        self.assertEqual(['3'], field.value())
        self.assertIn(DIGIT_KEY_USE, field.problem_text())
        _press(field.recorders()[0], Qt.Key.Key_F)
        self.assertEqual('', field.problem_text())

    def test_keybinding_field_refuses_dead_keys(self) -> None:
        """Accent (dead) keys, whose text reads back as a different key, are refused with an inline notice."""
        self.assertFalse(is_recordable_key(Qt.Key.Key_Dead_Acute))
        for key in (Qt.Key.Key_E, Qt.Key.Key_Eacute, Qt.Key.Key_F5, Qt.Key.Key_Space, Qt.Key.Key_Plus):
            self.assertTrue(is_recordable_key(key), key)
        field = KeybindingField()
        field.setValue(['E'])
        _press(field.recorders()[0], Qt.Key.Key_Dead_Acute)
        self.assertEqual(['E'], field.value())
        self.assertIn(UNRECORDABLE_KEY_NOTICE, field.problem_text())

    def test_modifier_bindings_offer_only_modifiers(self) -> None:
        """Modifier key settings use a combo box that only offers modifier combinations, or unbound."""
        self.modal.load_from_config(self.key_config)
        for key in self.key_config.get_keys():
            if not key.endswith('_modifier'):
                continue
            with self.subTest(key=key):
                control = self.modal._inputs[key]  # pylint: disable=protected-access
                assert isinstance(control, ModifierSettingField)
                for choice in control.choices():
                    self.assertTrue(all(part in ('Ctrl', 'Alt', 'Shift') for part in choice.split('+')) or choice == '')
                control.setValue(self.key_config.get(key))
                self.assertEqual(self.key_config.get(key), control.value())

    def test_entered_conflict_is_reported_inline(self) -> None:
        """Entering a key bound elsewhere shows the clash on both controls, without opening a dialog."""
        self.modal.load_from_config(self.key_config)
        first, second = KeyConfig.DRAW_TOOL_KEY, KeyConfig.TEXT_TOOL_KEY
        first_control = self.modal._inputs[first]  # pylint: disable=protected-access
        second_control = self.modal._inputs[second]  # pylint: disable=protected-access
        assert isinstance(first_control, KeybindingField) and isinstance(second_control, KeybindingField)
        self.assertEqual('', first_control.problem_text())
        second_control.setValue(first_control.value())
        self.assertIn(self.key_config.get_label(first).rstrip(':'), second_control.problem_text())
        self.assertIn(self.key_config.get_label(second).rstrip(':'), first_control.problem_text())
        second_control.setValue([])
        self.assertEqual('', first_control.problem_text())
        self.assertEqual('', second_control.problem_text())

    def test_size_field_round_trip(self) -> None:
        """A size setting reports the QSize it was given."""
        control = self.modal._inputs[AppConfig.DEFAULT_IMAGE_SIZE]  # pylint: disable=protected-access
        assert isinstance(control, SizeSettingField)
        control.setValue(QSize(640, 480))
        self.assertEqual(control.value(), QSize(640, 480))

    def _row(self, key: str) -> _Row:
        for row in self.modal._pages[self.config.get_category(key)].rows():  # pylint: disable=protected-access
            if row.key == key:
                return row
        raise AssertionError(f'No row for {key}')

    def test_restored_defaults_are_not_marked(self) -> None:
        """After every section restores its defaults, no row of any config shows as modified."""
        self.modal.load_from_config(self.key_config)
        pages = self.modal._pages.values()  # pylint: disable=protected-access
        for page in pages:
            for section in page.sections.values():
                if section.restore_button is not None:
                    section.restore_button.setEnabled(True)
                    section.restore_button.click()
        modified = [row.key for page in pages for row in page.rows() if row.is_modified()]
        self.assertEqual(modified, [])
        for page in pages:
            for section in page.sections.values():
                if section.restore_button is not None:
                    self.assertFalse(section.restore_button.isEnabled(), section.title)

    def test_modified_row_shows_marks_and_resets(self) -> None:
        """A row off its default shows the dot and reset button, and the button restores the default."""
        key = AppConfig.ADDED_FONT_DIR
        row = self._row(key)
        control = self.modal._inputs[key]  # pylint: disable=protected-access
        assert isinstance(control, DirectorySettingField)
        assert row.label_widget is not None and row.reset_button is not None
        control.setValue(self.config.get_default(key))
        self.assertFalse(row.label_widget.is_modified())
        self.assertTrue(row.reset_button.isHidden())
        control.setValue('/tmp/fonts')
        self.assertTrue(row.label_widget.is_modified())
        self.assertFalse(row.reset_button.isHidden())
        self.assertIn('(empty)', row.reset_button.toolTip())
        row.reset_button.click()
        self.assertEqual(control.value(), self.config.get_default(key))
        self.assertFalse(row.label_widget.is_modified())
        self.assertTrue(row.reset_button.isHidden())
        self.assertEqual(self.modal._changes[key], self.config.get_default(key))  # pylint: disable=protected-access

    def test_marks_compare_pending_value_to_default(self) -> None:
        """The marks follow the control, so an edit back to the default clears them before Save."""
        key = AppConfig.SELECTION_COLOR
        row = self._row(key)
        control = self.modal._inputs[key]  # pylint: disable=protected-access
        assert isinstance(control, ColorSettingField)
        assert row.label_widget is not None
        default = self.config.get_default(key)
        control.setValue('#ff112233')
        self.assertTrue(row.label_widget.is_modified())
        control.setValue(default)
        self.assertFalse(row.label_widget.is_modified())

    def test_restore_defaults_button_follows_section(self) -> None:
        """A section's Restore defaults button is enabled only while one of its rows is modified."""
        key = AppConfig.ADDED_FONT_DIR
        control = self.modal._inputs[key]  # pylint: disable=protected-access
        assert isinstance(control, DirectorySettingField)
        section = self.modal._pages['Files'].sections['Files']  # pylint: disable=protected-access
        assert section.restore_button is not None
        control.setValue(self.config.get_default(key))
        self.assertFalse(section.restore_button.isEnabled())
        control.setValue('/tmp/fonts')
        self.assertTrue(section.restore_button.isEnabled())
        section.restore_button.click()
        self.assertFalse(section.restore_button.isEnabled())
