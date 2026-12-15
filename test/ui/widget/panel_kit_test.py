"""Tests the panel component kit: PanelSection, PanelHeader, DisabledBanner, button weights, LabelColumnLayout and
the reset helper. Events are synthesized and nothing waits on the event loop."""
import sys
from unittest import mock

from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.ui.button_weight import ButtonWeight, button_weight, set_button_weight
from intrapaint.ui.ink_style import InkStyle
from intrapaint.ui.layout.label_column_layout import LabelColumnLayout, normalize_row_label
from intrapaint.ui.panel.panel_reset import reset_config_keys
from intrapaint.ui.widget.disabled_banner import DisabledBanner
from intrapaint.ui.widget.keycap_badge import KeycapBadge
from intrapaint.ui.widget.panel_header import HEADER_SPACING, MORE_TOOLTIP, PanelHeader, PanelPopover, RESET_TOOLTIP
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.section_popover import SectionPopover
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)


class _Values(QObject):
    """Stands in for a control with a value-changed signal."""
    changed = Signal(int)


class PanelSectionTest(IntraPaintTestCase):
    """Tests collapsing, remembering state, and the summary."""

    def _section(self, expanded: bool = True) -> PanelSection:
        section = PanelSection('Size', QLabel('body'), expanded=expanded)
        section.resize(240, 80)
        return section

    def test_click_toggles_and_emits(self) -> None:
        """Clicking the header collapses and expands the body, and reports the remembered choice."""
        section = self._section()
        reported: list[bool] = []
        section.expanded_changed.connect(reported.append)
        section.header_button.click()
        self.assertTrue(section.body.isHidden())
        self.assertFalse(section.is_expanded())
        section.header_button.click()
        self.assertFalse(section.body.isHidden())
        self.assertEqual(reported, [False, True])

    def test_restored_state_is_not_reported_twice(self) -> None:
        """Setting the state the section already has emits nothing, and a collapsed start hides the body."""
        section = self._section(expanded=False)
        self.assertTrue(section.body.isHidden())
        reported: list[bool] = []
        section.expanded_changed.connect(reported.append)
        section.set_expanded(False)
        self.assertEqual(reported, [])

    def test_forced_collapse_keeps_remembered_choice(self) -> None:
        """A forced collapse hides the body, ignores header clicks, and leaves the remembered choice alone."""
        section = self._section()
        section.set_forced_collapsed(True)
        self.assertTrue(section.body.isHidden())
        self.assertTrue(section.is_collapsed())
        self.assertTrue(section.is_expanded())
        section.header_button.click()
        self.assertTrue(section.is_expanded())
        self.assertTrue(section.body.isHidden())
        section.set_forced_collapsed(False)
        self.assertFalse(section.body.isHidden())

    def test_summary_follows_bound_signals(self) -> None:
        """A bound summary is computed immediately and again after each change signal."""
        values = _Values()
        state = {'size': 512}
        section = self._section()
        section.bind_summary(lambda: f'{state["size"]} x {state["size"]}', values.changed)
        self.assertEqual(section.summary(), '512 x 512')
        state['size'] = 768
        values.changed.emit(768)
        self.assertEqual(section.summary(), '768 x 768')
        self.assertEqual(section.header_button.accessibleDescription(), '768 x 768')

    def test_header_actions(self) -> None:
        """Header actions and keycaps are added to the header, outside the body."""
        section = self._section()
        button = QPushButton('LoRA')
        section.add_header_widget(button)
        badge = section.add_header_keycap('Q')
        self.assertIsInstance(badge, KeycapBadge)
        self.assertEqual(badge.text, 'Q')
        self.assertFalse(section.body.isAncestorOf(button))
        self.assertIs(button.parentWidget(), section)

    def test_removed_header_action_stays_shown_by_its_owner(self) -> None:
        """A removed action no longer follows the header's visibility, and adding it again restores that."""
        section = self._section()
        button = QPushButton('Save')
        section.add_header_widget(button)
        section.remove_header_widget(button)
        section.set_header_visible(False)
        self.assertFalse(button.isHidden())
        section.add_header_widget(button)
        self.assertTrue(button.isHidden())
        section.set_header_visible(True)
        self.assertFalse(button.isHidden())


    def test_header_minimum_fits_the_whole_title(self) -> None:
        """A header's minimum width grows with its title, so a layout never gives it less than the whole title, and a
        collapsed section's summary adds nothing to it."""
        short = PanelSection('Size', QLabel('body'))
        long = PanelSection('Size and resolution', QLabel('body'))
        short_width = short.header_button.minimumSizeHint().width()
        self.assertGreater(long.header_button.minimumSizeHint().width(), short_width)
        self.assertGreater(short_width, short.header_button.fontMetrics().horizontalAdvance('Size'))
        short.set_summary('512 x 512, batch 4')
        short.set_expanded(False)
        self.assertEqual(short.header_button.minimumSizeHint().width(), short_width)

    def test_detached_body_still_counts_toward_the_sections_size(self) -> None:
        """While the body is detached, the section's size hints include it as long as the section isn't collapsed, and
        restoring the body removes the stand-in."""
        section = self._section()
        attached = section.minimumSizeHint().height()
        section.detach_body()
        self.assertEqual(section.minimumSizeHint().height(), attached)
        section.set_forced_collapsed(True)
        self.assertLess(section.minimumSizeHint().height(), attached)
        section.set_forced_collapsed(False)
        self.assertEqual(section.minimumSizeHint().height(), attached)
        section.restore_body()
        self.assertEqual(section.minimumSizeHint().height(), attached)
        self.assertEqual(section.layout().count(), 2)

class PanelHeaderTest(IntraPaintTestCase):
    """Tests the panel header's buttons, key badge and popover."""

    def test_key_badge_hidden_without_key(self) -> None:
        """The keycap shows only while the header has key text."""
        header = PanelHeader('Brush', key_text='B')
        header.show()
        self.assertTrue(header.key_badge.isVisible())
        self.assertEqual(header.key_badge.text, 'B')
        header.set_key_text('')
        self.assertFalse(header.key_badge.isVisible())

    def test_reset_signal_and_tooltips(self) -> None:
        """The reset button emits reset_requested, and both icon-only buttons have tooltips."""
        header = PanelHeader('Brush')
        resets: list[bool] = []
        header.reset_requested.connect(lambda: resets.append(True))
        header.reset_button.click()
        self.assertEqual(resets, [True])
        self.assertEqual(header.reset_button.toolTip(), RESET_TOOLTIP)
        self.assertEqual(header.more_button.toolTip(), MORE_TOOLTIP)
        header.set_reset_tooltip('Ctrl+R')
        self.assertIn('Ctrl+R', header.reset_button.toolTip())
        header.set_reset_tooltip()
        self.assertEqual(header.reset_button.toolTip(), RESET_TOOLTIP)

    def test_more_button_follows_popover_content(self) -> None:
        """The More button is visible only while the popover has content, and clicking it asks the owner first."""
        header = PanelHeader('Brush')
        header.show()
        self.assertFalse(header.more_button.isVisible())
        content = QLabel('extra')
        header.set_popover_content(content)
        self.assertTrue(header.more_button.isVisible())
        self.assertIs(header.popover.content, content)
        requests: list[bool] = []
        header.more_requested.connect(lambda: requests.append(True))
        header.more_button.click()
        self.assertEqual(requests, [True])
        self.assertTrue(header.popover.isVisible())
        header.popover.hide()
        header.set_popover_content(None)
        self.assertFalse(header.more_button.isVisible())

    def test_set_name(self) -> None:
        """set_name changes the shown name."""
        header = PanelHeader('Brush')
        header.set_name('Eraser')
        self.assertEqual(header.name(), 'Eraser')


    def test_details_wrap_to_second_line_when_narrow(self) -> None:
        """The key and description share the name's line while they fit, and move to their own line when not."""
        header = PanelHeader('Generation area', key_text='G')
        header.set_description('Select an image region for AI image generation')
        header.show()
        header.resize(1000, header.sizeHint().height())
        self.assertFalse(header.is_wrapped)
        header.resize(300, header.sizeHint().height())
        self.assertTrue(header.is_wrapped)
        header.resize(1000, header.sizeHint().height())
        self.assertFalse(header.is_wrapped)

    def test_added_widget_sits_before_the_buttons_and_counts_toward_one_line(self) -> None:
        """A control added with add_widget sits on the first line before More, and widens the first line, so the
        description moves to the second line sooner."""
        header = PanelHeader('Image generation')
        header.set_description('WebUI')
        header.set_popover_content(QLabel('extra'))
        header.show()
        one_line = header.sizeHint().width()
        control = QPushButton('A mode selector')
        header.add_widget(control)
        self.assertEqual(header.sizeHint().width(), one_line + control.sizeHint().width() + HEADER_SPACING)
        header.resize(header.sizeHint())
        self.assertFalse(header.is_wrapped)
        self.assertLess(control.geometry().right(), header.more_button.geometry().left())
        header.resize(one_line, header.sizeHint().height())
        self.assertTrue(header.is_wrapped)

    def test_long_name_elides_and_keeps_full_text(self) -> None:
        """A name too long for the header ends with an ellipsis, shows its full text as a tooltip, and reads back in
        full."""
        name = 'Generation area'
        header = PanelHeader(name)
        header.show()
        header.resize(80, header.sizeHint().height())
        name_label = header._name_label  # pylint: disable=protected-access
        self.assertNotEqual(name_label.text(), name)
        self.assertEqual(name_label.toolTip(), name)
        self.assertEqual(header.name(), name)
        header.resize(1000, header.sizeHint().height())
        self.assertEqual(name_label.text(), name)


class PanelPopoverTest(IntraPaintTestCase):
    """Tests where a popover opens beside its anchor."""

    def setUp(self) -> None:
        super().setUp()
        self.anchor = QWidget()
        self.anchor.resize(120, 30)
        self.popover = PanelPopover(self.anchor)
        content = QLabel('content')
        content.setMinimumSize(200, 120)
        self.popover.set_content(content)
        self.screen = app.primaryScreen().availableGeometry()

    def tearDown(self) -> None:
        self.popover.hide()
        self.anchor.hide()
        super().tearDown()

    def _place_anchor(self, y: int) -> None:
        self.anchor.move(self.screen.left() + 40, y)
        self.anchor.show()

    def _anchor_rect(self) -> QRect:
        return QRect(self.anchor.mapToGlobal(QPoint(0, 0)), self.anchor.size())

    def test_opens_below_with_room_there(self) -> None:
        """An anchor near the top of the screen gets the popover under it."""
        self._place_anchor(self.screen.top() + 20)
        self.popover.popup_below(self.anchor, align_left=True)
        anchor = self._anchor_rect()
        self.assertGreater(self.popover.frameGeometry().top(), anchor.bottom())
        # The offscreen platform offsets windows by a frame margin, so this checks which edge it lines up with:
        right_aligned_x = anchor.right() + 1 - self.popover.width()
        self.assertLess(abs(self.popover.x() - anchor.left()), abs(self.popover.x() - right_aligned_x))

    def test_opens_above_near_the_bottom(self) -> None:
        """An anchor at the bottom of the screen, as in a bottom dock, gets the popover above it, on the screen."""
        self._place_anchor(self.screen.bottom() - 40)
        self.popover.popup_below(self.anchor, align_left=True)
        anchor = self._anchor_rect()
        geometry = self.popover.frameGeometry()
        self.assertLess(geometry.bottom(), anchor.top())
        self.assertTrue(self.screen.contains(geometry), geometry)

    def test_outline_surrounds_content(self) -> None:
        """The popover's edge pixels are the dock outline color, and its interior keeps the background."""
        self._place_anchor(self.screen.top() + 20)
        self.popover.popup_below(self.anchor)
        image = self.popover.grab().toImage()
        width, height = image.width(), image.height()
        edge = app.style().colors.panel_edge.name()  # type: ignore[attr-defined]
        for x, y in ((0, height // 2), (width - 1, height // 2), (width // 2, 0), (width // 2, height - 1)):
            self.assertEqual(image.pixelColor(x, y).name(), edge, f'({x}, {y}) is not outlined')
        self.assertNotEqual(image.pixelColor(width // 2, 3).name(), edge)

    def test_shrinks_to_the_room_but_not_below_its_minimum(self) -> None:
        """A requested height taller than the room on either side shrinks to that room, but not below the content's
        minimum."""
        self._place_anchor(self.screen.center().y())
        self.popover.popup_below(self.anchor, height=self.screen.height() * 2)
        anchor = self._anchor_rect()
        room = max(self.screen.bottom() - anchor.bottom(), anchor.top() - self.screen.top())
        self.assertLessEqual(self.popover.height(), room)
        self.assertGreaterEqual(self.popover.height(), self.popover.minimumSizeHint().height())


class DisabledBannerTest(IntraPaintTestCase):
    """Tests the disabled banner's message and fix button."""

    def test_fix_button(self) -> None:
        """The fix button emits fix_requested, and an empty fix text hides it."""
        banner = DisabledBanner('"Sky inpaint 3" is locked', 'Unlock')
        banner.show()
        fixes: list[bool] = []
        banner.fix_requested.connect(lambda: fixes.append(True))
        self.assertTrue(banner.fix_button.isVisible())
        banner.fix_button.click()
        self.assertEqual(fixes, [True])
        banner.set_fix('')
        self.assertFalse(banner.fix_button.isVisible())
        banner.set_message('Other')
        self.assertEqual(banner.message(), 'Other')


class ButtonWeightTest(IntraPaintTestCase):
    """Tests the four button weights."""

    def test_weights_replace_each_other(self) -> None:
        """Each weight reads back as set, and setting one clears the previous."""
        button = QPushButton('Go')
        for weight in (ButtonWeight.PRIMARY, ButtonWeight.DANGER, ButtonWeight.FLAT, ButtonWeight.STANDARD,
                       ButtonWeight.DANGER):
            set_button_weight(button, weight)
            self.assertEqual(button_weight(button), weight)
        self.assertFalse(button.isFlat())

    def test_danger_text_uses_signal_color(self) -> None:
        """A danger button's text is drawn in the signal color, and a standard button's is not."""
        style = QApplication.style()
        if not isinstance(style, InkStyle):
            self.skipTest('Requires the Ink style')
        signal = style.colors.signal

        def _has_signal_pixels(weight: ButtonWeight) -> bool:
            button = QPushButton('Delete everything')
            set_button_weight(button, weight)
            button.resize(160, 32)
            image = button.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
            for y in range(image.height()):
                for x in range(image.width()):
                    color = QColor(image.pixel(x, y))
                    if abs(color.red() - signal.red()) < 8 and abs(color.green() - signal.green()) < 8 \
                            and abs(color.blue() - signal.blue()) < 8:
                        return True
            return False
        self.assertTrue(_has_signal_pixels(ButtonWeight.DANGER))
        self.assertFalse(_has_signal_pixels(ButtonWeight.STANDARD))


class LabelColumnLayoutTest(IntraPaintTestCase):
    """Tests the shared label column."""

    def test_labels_are_normalized(self) -> None:
        """Trailing colons and whitespace are removed from row labels."""
        self.assertEqual(normalize_row_label(' Sampling method: '), 'Sampling method')
        self.assertEqual(normalize_row_label('Seed'), 'Seed')

    def test_rows_share_a_label_column(self) -> None:
        """Fields of different rows start at the same x position, whatever their label widths."""
        host = QWidget()
        layout = LabelColumnLayout(host)
        short_field, long_field = QLineEdit(), QLineEdit()
        label = layout.add_row('Seed:', short_field)
        layout.add_row('Sampling method', long_field)
        host.resize(300, 100)
        host.show()
        layout.activate()
        self.assertEqual(label.text(), 'Seed')
        self.assertIs(label.buddy(), short_field)
        self.assertEqual(short_field.x(), long_field.x())
        self.assertGreater(short_field.x(), label.width() - 1)


class ResetConfigKeysTest(IntraPaintTestCase):
    """Tests restoring declared config keys to their defaults."""

    def test_reset_restores_declared_keys_only(self) -> None:
        """Declared keys return to their defaults, and other keys keep their values."""
        config = self.app_config
        declared, other = self._two_int_keys(config)
        for key in (declared, other):
            config.set(key, config.get_default(key) + 1)
        self.assertTrue(reset_config_keys(config, [declared]))
        self.assertEqual(config.get(declared), config.get_default(declared))
        self.assertEqual(config.get(other), config.get_default(other) + 1)

    def test_reset_without_changes_does_nothing(self) -> None:
        """Keys already at their defaults report no change and record no undo step."""
        config = self.app_config
        declared, _ = self._two_int_keys(config)
        undo_count = self.undo_stack.undo_count()
        self.assertFalse(reset_config_keys(config, [declared], self.undo_stack))
        self.assertEqual(self.undo_stack.undo_count(), undo_count)

    def test_reset_is_one_undo_step(self) -> None:
        """With an undo stack, resetting several keys is one step that undo and redo both apply fully."""
        config = self.app_config
        first, second = self._two_int_keys(config)
        for key in (first, second):
            config.set(key, config.get_default(key) + 1)
        undo_count = self.undo_stack.undo_count()
        self.assertTrue(reset_config_keys(config, [first, second], self.undo_stack))
        self.assertEqual(self.undo_stack.undo_count(), undo_count + 1)
        self.undo_stack.undo()
        self.assertEqual(config.get(first), config.get_default(first) + 1)
        self.assertEqual(config.get(second), config.get_default(second) + 1)
        self.undo_stack.redo()
        self.assertEqual(config.get(first), config.get_default(first))
        self.assertEqual(config.get(second), config.get_default(second))

    def test_unknown_key(self) -> None:
        """An undeclared key raises KeyError."""
        with self.assertRaises(KeyError):
            reset_config_keys(self.app_config, ['no such key'])

    @staticmethod
    def _two_int_keys(config: AppConfig) -> tuple[str, str]:
        keys = [key for key in config.get_keys() if config.get_data_type(key) == 'int'
                and isinstance(config.get_default(key), int) and not isinstance(config.get_default(key), bool)
                and not _has_options(config, key)]
        return keys[0], keys[1]


def _has_options(config: AppConfig, key: str) -> bool:
    try:
        return len(config.get_options(key)) > 0
    except RuntimeError:
        return False


class PinnedPopoverTest(IntraPaintTestCase):
    """Tests `PanelPopover.set_pinned` on a section popover: it survives another window showing, and hides with its
    owner."""

    def setUp(self) -> None:
        super().setUp()
        self.owner = QWidget()
        QVBoxLayout(self.owner)
        self.body = QLabel('body')
        self.section = PanelSection('Section', self.body, expanded=False)
        self.owner.layout().addWidget(self.section)
        self.owner.resize(200, 200)
        self.owner.show()
        self.popover = SectionPopover(self.owner)
        self.popover.open_section(self.section)

    def tearDown(self) -> None:
        self.popover.set_pinned(False)
        self.popover.hide()
        self.owner.hide()
        super().tearDown()

    def test_pinned_popover_stays_open_beside_a_dialog(self) -> None:
        """A pinned popover keeps its section's body and its place while a dialog shows, and unpins to a popup."""
        geometry = self.popover.geometry()
        self.popover.set_pinned(True)
        self.assertTrue(self.popover.isVisible())
        self.assertIs(self.popover.section, self.section)
        self.assertIs(self.popover.content, self.body)
        self.assertLessEqual(abs(self.popover.x() - geometry.x()) + abs(self.popover.y() - geometry.y()), 4)
        dialog = QDialog(self.owner)
        dialog.show()
        self.assertTrue(self.popover.isVisible())
        dialog.hide()
        self.popover.set_pinned(False)
        self.assertEqual(self.popover.windowType(), Qt.WindowType.Popup)
        self.assertTrue(self.popover.isVisible())
        self.assertIs(self.popover.content, self.body)

    def test_pinning_passes_through_a_plain_window_type(self) -> None:
        """Pinning and unpinning set a plain window type between Popup and Tool, which makes Qt's Wayland plugin
        replace the surface instead of giving it a second role (`PanelPopover.set_pinned`)."""
        types: list[Qt.WindowType] = []
        set_flags = self.popover.setWindowFlags

        def record(flags: Qt.WindowType) -> None:
            types.append(flags & Qt.WindowType.WindowType_Mask)
            set_flags(flags)

        with mock.patch.object(self.popover, 'setWindowFlags', side_effect=record):
            self.popover.set_pinned(True)
            self.assertEqual(types, [Qt.WindowType.Window, Qt.WindowType.Tool])
            types.clear()
            self.popover.set_pinned(False)
            self.assertEqual(types, [Qt.WindowType.Window, Qt.WindowType.Popup])
        self.assertTrue(self.popover.isVisible())

    def test_unpinned_popover_closes_when_a_dialog_shows(self) -> None:
        """Without a pin, a dialog closes the popover and the body returns to its section."""
        dialog = QDialog(self.owner)
        dialog.show()
        self.assertFalse(self.popover.isVisible())
        self.assertIsNone(self.popover.section)
        dialog.hide()

    def test_pinned_popover_hides_with_its_owner(self) -> None:
        self.popover.set_pinned(True)
        self.owner.hide()
        self.assertFalse(self.popover.isVisible())
        self.assertIsNone(self.popover.section)
