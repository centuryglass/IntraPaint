"""Tests which key presses HotkeyFilter sees."""
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from intrapaint.config.key_config import KeyConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.ui.input_fields.number_field import NumberField
from test.base_test_case import IntraPaintTestCase, press_key

BINDING_ID = 'hotkey_filter_test_binding'


def _key_press() -> QKeyEvent:
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F12, Qt.KeyboardModifier.NoModifier)


class HotkeyFilterTest(IntraPaintTestCase):
    """Tests that HotkeyFilter handles key presses sent to windows that have taken focus."""

    def setUp(self) -> None:
        super().setUp()
        self.action = MagicMock(return_value=True)
        self.hotkey_filter.register_keybinding(BINDING_ID, self.action, QKeySequence(Qt.Key.Key_F12))
        self.widget = QWidget()
        self.widget.winId()  # Creates the QWindow.
        window = self.widget.windowHandle()
        assert window is not None
        self.window = window

    def test_window_that_takes_focus_is_watched(self) -> None:
        """A key press sent to a window runs its binding once the window has taken focus."""
        app = QApplication.instance()
        assert isinstance(app, QGuiApplication)
        app.focusWindowChanged.emit(self.window)
        self.assertTrue(QApplication.sendEvent(self.window, _key_press()))
        self.action.assert_called_once()

    def test_unfocused_window_is_not_watched(self) -> None:
        """A key press sent to a window that never took focus doesn't run any binding."""
        QApplication.sendEvent(self.window, _key_press())
        self.action.assert_not_called()

    def test_key_sent_to_widget_skips_bindings(self) -> None:
        """A key press sent straight to a widget doesn't pass through a QWindow, so no binding sees it."""
        self.hotkey_filter.watch_window(self.window)
        QApplication.sendEvent(self.widget, _key_press())
        self.action.assert_not_called()

    def test_watching_twice_runs_binding_once(self) -> None:
        """Watching a window again doesn't install the filter a second time."""
        self.hotkey_filter.watch_window(self.window)
        self.hotkey_filter.watch_window(self.window)
        self.action.return_value = False
        QApplication.sendEvent(self.window, _key_press())
        self.action.assert_called_once()

    def test_key_claim_skips_bindings(self) -> None:
        """A claim that returns True lets the key through with no binding run, and removing it restores the binding."""
        self.hotkey_filter.watch_window(self.window)
        claimed: list[Qt.Key] = []

        def _claims(event: QKeyEvent) -> bool:
            claimed.append(Qt.Key(event.key()))
            return True
        self.hotkey_filter.register_key_claim('hotkey_filter_test_claim', _claims)
        QApplication.sendEvent(self.window, _key_press())
        self.assertEqual([Qt.Key.Key_F12], claimed)
        self.action.assert_not_called()
        self.hotkey_filter.remove_keybinding('hotkey_filter_test_claim')
        self.assertTrue(QApplication.sendEvent(self.window, _key_press()))
        self.action.assert_called_once()
        self.assertEqual([Qt.Key.Key_F12], claimed)

    def test_key_claim_that_declines_keeps_bindings(self) -> None:
        """A claim that returns False leaves the bindings to run."""
        self.hotkey_filter.watch_window(self.window)
        self.hotkey_filter.register_key_claim('hotkey_filter_test_claim', lambda _event: False)
        self.assertTrue(QApplication.sendEvent(self.window, _key_press()))
        self.action.assert_called_once()

    def test_escape_in_other_window_activates_default_focus_window(self) -> None:
        """Escape in a field of a floating panel activates the window holding the default focus widget."""
        floating = QWidget()
        field = QLineEdit(floating)
        QVBoxLayout(floating).addWidget(field)
        main = QWidget()
        target = QWidget(main)
        for widget in (floating, main):
            widget.show()
        hotkeys = self.hotkey_filter
        hotkeys.set_default_focus(target)
        escape = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        # Offscreen windows never become active, so report the field as focused directly.
        with patch.object(QApplication, 'focusWidget', new=staticmethod(lambda: field)), \
                patch.object(QWidget, 'activateWindow') as activate:
            self.assertTrue(hotkeys.eventFilter(field, escape))
        activate.assert_called_once()

    def test_modifiers_in_key_sequence_are_required(self) -> None:
        """A binding registered as 'Shift+Z' runs only while Shift is held, and leaves plain Z unbound."""
        action = MagicMock(return_value=True)
        hotkeys = self.hotkey_filter
        hotkeys.register_keybinding('hotkey_filter_test_shift_z', action, QKeySequence('Shift+Z'))
        z_press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.NoModifier)
        for held, expect_handled in ((Qt.KeyboardModifier.NoModifier, False),
                                     (Qt.KeyboardModifier.ShiftModifier, True)):
            # Offscreen key events don't update the application's modifier state, so report it directly.
            with patch.object(QApplication, 'keyboardModifiers', new=staticmethod(lambda mods=held: mods)):
                self.assertEqual(hotkeys.eventFilter(self.window, z_press), expect_handled)
        action.assert_called_once()


class HotkeyFilterZoomKeyTest(IntraPaintTestCase):
    """Tests that the bare zoom keys, which are also typed characters, don't fire while a text field has focus."""

    def setUp(self) -> None:
        super().setUp()
        self.zoom_out = MagicMock(return_value=True)
        self.zoom_in = MagicMock(return_value=True)
        hotkeys = self.hotkey_filter
        hotkeys.register_config_keybinding('zoom_key_test_out', self.zoom_out, KeyConfig.ZOOM_OUT)
        hotkeys.register_config_keybinding('zoom_key_test_in', self.zoom_in, KeyConfig.ZOOM_IN)
        self.widget = QWidget()
        self.field = QLineEdit(self.widget)
        self.widget.show()
        window = self.widget.windowHandle()
        assert window is not None
        self.window = window

    def _press(self, key: Qt.Key, modifiers: Qt.KeyboardModifier, focused: QWidget | None) -> None:
        # Offscreen key events don't update the application's focus or modifier state, so report them directly.
        with patch.object(QApplication, 'keyboardModifiers', new=staticmethod(lambda: modifiers)), \
                patch.object(QApplication, 'focusWidget', new=staticmethod(lambda: focused)):
            self.hotkey_filter.eventFilter(self.window, QKeyEvent(QEvent.Type.KeyPress, key, modifiers))

    def test_minus_zooms_out_unless_typing(self) -> None:
        """Minus zooms out with no text field focused, and types into the focused field otherwise."""
        self._press(Qt.Key.Key_Minus, Qt.KeyboardModifier.NoModifier, self.field)
        self.zoom_out.assert_not_called()
        self._press(Qt.Key.Key_Minus, Qt.KeyboardModifier.NoModifier, None)
        self.zoom_out.assert_called_once()

    def test_plus_and_equals_zoom_in_unless_typing(self) -> None:
        """Both the plus key, which needs Shift, and the equals key zoom in with no text field focused."""
        for key, modifiers in ((Qt.Key.Key_Plus, Qt.KeyboardModifier.ShiftModifier),
                               (Qt.Key.Key_Equal, Qt.KeyboardModifier.NoModifier)):
            with self.subTest(key=key):
                self.zoom_in.reset_mock()
                self._press(key, modifiers, self.field)
                self.zoom_in.assert_not_called()
                self._press(key, modifiers, None)
                self.zoom_in.assert_called_once()


class HotkeyFilterHeldKeyTest(IntraPaintTestCase):
    """Tests tracking of a key that is held down, as the pan key is."""

    def setUp(self) -> None:
        super().setUp()
        self.changes: list[bool] = []
        self.filter = self.hotkey_filter
        self.filter.register_held_key('held_key_test', self.changes.append, KeyConfig.PAN_VIEW_KEY)
        self.widget = QWidget()
        self.widget.winId()  # Creates the QWindow.
        window = self.widget.windowHandle()
        assert window is not None
        self.window = window
        self.filter.watch_window(window)

    def tearDown(self) -> None:
        self.filter.remove_keybinding('held_key_test')
        super().tearDown()

    def _send(self, event_type: QEvent.Type, auto_repeat: bool = False) -> None:
        QApplication.sendEvent(self.window, QKeyEvent(event_type, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier,
                                                      '', auto_repeat))

    def test_press_and_release_report_the_hold(self) -> None:
        """The hold starts at the press and ends at the release, and key repeats change nothing."""
        self._send(QEvent.Type.KeyPress)
        self._send(QEvent.Type.KeyPress, auto_repeat=True)
        self._send(QEvent.Type.KeyRelease, auto_repeat=True)
        self.assertEqual([True], self.changes)
        self._send(QEvent.Type.KeyRelease)
        self.assertEqual([True, False], self.changes)

    def test_focused_text_field_keeps_the_key(self) -> None:
        """Space typed into a text field doesn't start a hold."""
        field = QLineEdit(self.widget)
        self.widget.show()
        with patch.object(QApplication, 'focusWidget', new=staticmethod(lambda: field)):
            self._send(QEvent.Type.KeyPress)
        self.assertEqual([], self.changes)

    def test_losing_window_focus_ends_the_hold(self) -> None:
        """A key that is released in another window can't leave the hold stuck."""
        self._send(QEvent.Type.KeyPress)
        self.filter.watch_window(None)
        self.assertEqual([True, False], self.changes)

    def test_regaining_focus_reports_modifiers_changed_elsewhere(self) -> None:
        """A modifier released while another app had focus emits `modifiers_changed` when a window regains focus."""
        reported: list[Qt.KeyboardModifier] = []
        self.filter.modifiers_changed.connect(reported.append)
        shift = Qt.KeyboardModifier.ShiftModifier
        none = Qt.KeyboardModifier.NoModifier
        with patch.object(QApplication, 'queryKeyboardModifiers', return_value=shift):
            self.filter.watch_window(self.window)
        self.filter.watch_window(None)
        with patch.object(QApplication, 'queryKeyboardModifiers', return_value=none):
            self.filter.watch_window(self.window)
            self.filter.watch_window(self.window)
        self.assertEqual([shift, none], reported)

    def test_removing_the_binding_ends_the_hold(self) -> None:
        """Removing the binding releases the key."""
        self._send(QEvent.Type.KeyPress)
        self.filter.remove_keybinding('held_key_test')
        self.assertEqual([True, False], self.changes)
        self._send(QEvent.Type.KeyPress)
        self.assertEqual([True, False], self.changes)

    def test_key_is_not_consumed(self) -> None:
        """The press still reaches other handlers, such as a focused button."""
        press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
        self.assertFalse(self.filter.eventFilter(self.window, press))
        self.assertEqual([True], self.changes)


class HotkeyFilterConfigRebindTest(IntraPaintTestCase):
    """Tests that config keybindings follow their config key only while registered."""

    def setUp(self) -> None:
        super().setUp()
        self.filter = self.hotkey_filter

    def tearDown(self) -> None:
        self.filter.remove_keybinding('rebind_test')
        super().tearDown()

    def _bindings_for_id(self) -> list[HotkeyFilter.KeyBinding]:
        return [binding for bindings in self.filter._bindings.values()  # pylint: disable=protected-access
                for binding in bindings if binding.str_id == 'rebind_test']

    def test_removed_keybinding_stays_removed(self) -> None:
        """Changing a config key doesn't bring back a binding removed under its ID."""
        self.filter.register_config_keybinding('rebind_test', MagicMock(), KeyConfig.ERASER_TOOL_KEY)
        self.filter.remove_keybinding('rebind_test')
        self.key_config.set(KeyConfig.ERASER_TOOL_KEY, ['Ctrl+F9'])
        self.assertEqual([], self._bindings_for_id())

    def test_removed_held_key_stays_removed(self) -> None:
        """Changing a config key doesn't bring back a held-key binding removed under its ID."""
        self.filter.register_held_key('rebind_test', MagicMock(), KeyConfig.PAN_VIEW_KEY)
        self.filter.remove_keybinding('rebind_test')
        self.key_config.set(KeyConfig.PAN_VIEW_KEY, ['Ctrl+F9'])
        self.assertEqual([], [b for b in self.filter._held_bindings  # pylint: disable=protected-access
                              if b.str_id == 'rebind_test'])

    def test_registration_uses_stored_key(self) -> None:
        """A binding registered after its config key changes is registered under the stored key."""
        self.key_config.set(KeyConfig.ERASER_TOOL_KEY, ['Ctrl+F9'])
        self.filter.register_config_keybinding('rebind_test', MagicMock(), KeyConfig.ERASER_TOOL_KEY)
        matches = self._bindings_for_id()
        self.assertEqual(1, len(matches))
        self.assertEqual(Qt.Key.Key_F9, matches[0].key)

    def test_held_key_registration_uses_stored_key(self) -> None:
        """A held key registered after its config key changes is registered under the stored key."""
        self.key_config.set(KeyConfig.PAN_VIEW_KEY, ['F9'])
        self.filter.register_held_key('rebind_test', MagicMock(), KeyConfig.PAN_VIEW_KEY)
        matches = [binding for binding in self.filter._held_bindings  # pylint: disable=protected-access
                   if binding.str_id == 'rebind_test']
        self.assertEqual([Qt.Key.Key_F9], [binding.key for binding in matches])

    def test_registered_keybinding_follows_key_change(self) -> None:
        """A binding that wasn't removed is re-registered under the new key."""
        self.filter.register_config_keybinding('rebind_test', MagicMock(), KeyConfig.ERASER_TOOL_KEY)
        self.key_config.set(KeyConfig.ERASER_TOOL_KEY, ['Ctrl+F9'])
        matches = self._bindings_for_id()
        self.assertEqual(1, len(matches))
        self.assertEqual(Qt.Key.Key_F9, matches[0].key)

    def test_comma_binding_registers(self) -> None:
        """A bound comma key, bare or with a modifier, registers as the comma key."""
        self.filter.register_config_keybinding('rebind_test', MagicMock(), KeyConfig.ERASER_TOOL_KEY)
        self.key_config.set(KeyConfig.ERASER_TOOL_KEY, [',', 'Ctrl+,'])
        matches = self._bindings_for_id()
        self.assertEqual([Qt.Key.Key_Comma, Qt.Key.Key_Comma], [binding.key for binding in matches])
        self.assertEqual({Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier},
                         {binding.modifiers for binding in matches})

class HotkeyFilterNumberFieldTest(IntraPaintTestCase):
    """Tests that a focused NumberField keeps the keys it handles, ahead of keybindings on the same keys."""

    def setUp(self) -> None:
        super().setUp()
        self.parent_widget = QWidget()
        self.field = NumberField('n', 5, 0, 10, parent=self.parent_widget)
        self.field.set_pressure_link_available(True)
        self.parent_widget.show()
        self.bindings = {}
        for key in (Qt.Key.Key_Right, Qt.Key.Key_F2, Qt.Key.Key_Space):
            action = MagicMock(return_value=True)
            self.bindings[key] = action
            self.hotkey_filter.register_keybinding(f'number_field_test_{key}', action, QKeySequence(key))

    def _press(self, key: Qt.Key, focused: QWidget | None) -> None:
        with patch.object(QApplication, 'focusWidget', new=staticmethod(lambda: focused)):
            press_key(self.hotkey_filter, self.parent_widget, key)

    def test_focused_field_keeps_its_keys(self) -> None:
        """A focused field takes Right, F2 and Space from their bindings, and the key reaches its own handler."""
        self.field.setFocus()
        self._press(Qt.Key.Key_Right, self.field)
        self._press(Qt.Key.Key_F2, self.field)
        self._press(Qt.Key.Key_Space, self.field)
        for action in self.bindings.values():
            action.assert_not_called()

    def test_unfocused_field_leaves_bindings_running(self) -> None:
        """With no number field focused, the bindings on those keys run."""
        for key, action in self.bindings.items():
            self._press(key, None)
            action.assert_called_once()

    def test_number_field_counts_as_using_keys(self) -> None:
        """A focused number field keeps Space from starting a held-key press."""
        with patch.object(QApplication, 'focusWidget', new=staticmethod(lambda: self.field)):
            self.assertTrue(HotkeyFilter._focused_widget_uses_keys())  # pylint: disable=protected-access
