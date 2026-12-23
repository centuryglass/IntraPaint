"""Text tool control panel: the text box, then Font, Style, Gradient, Position and size, Advanced and Preview sections.

The panel is a view over one `TextRect`, which it stores in `Cache.TEXT_TOOL_PARAMS` and sends to the text tool with
`text_rect_changed`. X and Y are the layer position, sent with `offset_changed`.

- Font: a filter field over the font list, with each family drawn in its own font, then Size with a px / pt choice.
  Its smaller form is an editable font combo whose completer filters the same way.
- Style: Bold, Italic, Underline and Strikethrough toggles, alignment, the Text and Background rows, and Box fit.
  - Text: its swatch, and a Color | Gradient switch over `TextRect.text_gradient`.
  - Background: its swatch, "Use background color", and a None | Color | Gradient fill switch over
    `TextRect.fill_background` and `background_gradient`.
  - While a target uses Gradient, its swatch previews that gradient, and clicking it points the Gradient section's
    editor at the target.
  - Box fit is one choice over the `TextRect` scale mode: Free, Fit font (`scale_text_to_bounds`) or Fit box
    (`scale_bounds_to_text`). An "Overflows" badge shows while the text is larger than its box.
- Gradient: shown while the text or the background uses a gradient. It holds one `GradientEditor`, which edits
  `Cache.GRADIENT` for the text and `Cache.GRADIENT_SECONDARY` for the background. While both use one, a Text |
  Background switch at its top picks the target, saved in `Cache.TEXT_TOOL_GRADIENT_TARGET`.
- Position and size: the shared `GeometryBlock`.
- Advanced: Stretch, Overline, Fixed pitch and Kerning, collapsed by default.
- Preview: the text drawn in its box, with a legend. It is decorative: it hides where it doesn't fit.

The text rect holds its own frozen copies of its gradients (`TextRect.text_gradient`). Choosing Gradient, or changing
the shared gradient while a target uses it, copies the shared gradient in. Showing a text rect writes its gradients into
the shared keys, as showing its text color writes `Cache.LAST_BRUSH_COLOR`, so the editor shows the active layer's
gradients.

The panel is a `intrapaint.ui.layout.panel_fit.FitContent`, planned in the space the Tools panel gives it:
- Side: one column, or two where they fit across, with the preview beside the text box. The panel scrolls.
- Strip: columns of up to `strip_section_max_width()`: the text box over the preview, Font, then Style, Gradient,
  Position and size, and Advanced. Those stack in a column while they fit the strip's height
  (`intrapaint.ui.layout.column_packing`). Font takes the strip's height for its list, so it always has a column to
  itself. Section headers are optional.
- Advanced is optional: a plan without room for it moves it to `overflow_content`, which the Tools panel shows in its
  More popover.
- The Gradient section opens where the editor fits, ahead of the preview, Advanced and section headers. Otherwise it
  collapses to its header, which opens the editor in a popover when clicked. Its header always shows, so the popover is
  always reachable. The panel's minimum size counts only the collapsed header, so turning a gradient on never makes a
  strip taller.
"""
# pylint: disable=too-many-lines
# One panel class: every control edits the panel's text rect through `_changed` and is set from it by `_show_values`.
import os.path
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QLinearGradient, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QCompleter, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.text_rect import SCALE_MODE_BOUNDS_TO_TEXT, SCALE_MODE_NONE, SCALE_MODE_TEXT_TO_BOUNDS, TextRect
from intrapaint.ui.ink_style import signal_color
from intrapaint.ui.input_fields.geometry_block import HEIGHT, WIDTH, X, Y, GeometryBlock, bind_step_keys
from intrapaint.ui.input_fields.number_field import FIELD_HEIGHT, NumberField
from intrapaint.ui.input_fields.plain_text_edit import PlainTextEdit
from intrapaint.ui.input_fields.segmented_control import DisplayMode, Segment, SegmentedControl
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.dock_panel import QWIDGETSIZE_MAX
from intrapaint.ui.layout.panel_fit import REQUIRED, FitItem, FitPlanner, Orientation, Placement
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.panel.tool_control_panels.gradient_target_section import GradientTarget, GradientTargetSection
from intrapaint.ui.panel.tool_control_panels.text_preview import TextPreview, text_overflows
from intrapaint.ui.widget.color_button import ColorButton
from intrapaint.ui.widget.gradient_editor import GradientEditor
from intrapaint.ui.widget.gradient_source_swatch import GradientSourceSwatch
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.undo_stack import UndoStack, UndoStackRef
from intrapaint.util.layout import add_layout, clear_grid
from intrapaint.util.shared_constants import RESOURCES_DIR, SMALL_ICON_SIZE
from intrapaint.util.shared_text import join_display_list, keys_tooltip
from intrapaint.util.signals_blocked import signals_blocked
from intrapaint.util.visual.gradient import Gradient
from intrapaint.util.visual.image_utils import get_color_icon

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.text_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


TEXT_INPUT_PLACEHOLDER = _tr('Enter text')
FONT_SECTION_TITLE = _tr('Font')
STYLE_SECTION_TITLE = _tr('Style')
POSITION_SECTION_TITLE = _tr('Position and size')
ADVANCED_SECTION_TITLE = _tr('Advanced')
PREVIEW_SECTION_TITLE = _tr('Preview')
FONT_FILTER_PLACEHOLDER = _tr('Type to filter fonts')
FONT_LIST_TOOLTIP = _tr('Font family')
SIZE_LABEL = _tr('Size')
SIZE_TOOLTIP = _tr('Font size')
UNIT_PIXELS = _tr('px')
UNIT_POINTS = _tr('pt')
UNIT_PIXELS_TOOLTIP = _tr('Font size in pixels')
UNIT_POINTS_TOOLTIP = _tr('Font size in points')
PIXEL_SUFFIX = _tr(' px')
POINT_SUFFIX = _tr(' pt')
FONT_SUMMARY = _tr('{family}, {size}')

BOLD_LABEL = _tr('Bold')
ITALIC_LABEL = _tr('Italic')
UNDERLINE_LABEL = _tr('Underline')
STRIKETHROUGH_LABEL = _tr('Strikethrough')
OVERLINE_LABEL = _tr('Overline')
FIXED_PITCH_LABEL = _tr('Fixed pitch')
KERNING_LABEL = _tr('Kerning')
ALIGN_LEFT_LABEL = _tr('Align left')
ALIGN_CENTER_LABEL = _tr('Align center')
ALIGN_RIGHT_LABEL = _tr('Align right')
TEXT_COLOR_LABEL = _tr('Text')
BACKGROUND_COLOR_LABEL = _tr('Background')
TEXT_COLOR_TOOLTIP = _tr('Text color. It is the same color the brush uses.')
BACKGROUND_COLOR_TOOLTIP = _tr('Background color, drawn behind the text while "Fill behind text" is on')
USE_BACKGROUND_COLOR_LABEL = _tr('Use background color')
USE_BACKGROUND_COLOR_TOOLTIP = _tr('Set the text box fill color to the current background color')
PAINT_COLOR_LABEL = _tr('Color')
PAINT_GRADIENT_LABEL = _tr('Gradient')
TEXT_PAINT_COLOR_TOOLTIP = _tr('Draw the text in the text color')
TEXT_PAINT_GRADIENT_TOOLTIP = _tr('Draw the text with the gradient in the Gradient section, stretched over the text '
                                  'box')
FILL_NONE_LABEL = _tr('No fill')
FILL_NONE_TOOLTIP = _tr('Leave the text box background transparent')
FILL_COLOR_TOOLTIP = _tr('Fill the text box with the background color')
FILL_GRADIENT_TOOLTIP = _tr('Fill the text box with the gradient in the Gradient section, stretched over the box')
GRADIENT_TARGET_TOOLTIP = _tr('Which gradient the editor changes: the text\'s or the background\'s')
BOX_FIT_LABEL = _tr('Box fit')
BOX_FIT_FREE = _tr('Free')
BOX_FIT_FONT = _tr('Fit font')
BOX_FIT_BOX = _tr('Fit box')
BOX_FIT_FREE_TOOLTIP = _tr('Free: the font size and the box size are set separately')
BOX_FIT_FONT_TOOLTIP = _tr('Fit font: the font size changes to fit the text in the box')
BOX_FIT_BOX_TOOLTIP = _tr('Fit box: the box resizes to fit the text')
OVERFLOW_BADGE = _tr('Overflows')
OVERFLOW_TOOLTIP = _tr('The text is larger than its box, so part of it is cut off. Enlarge the box, or pick Fit font '
                       'or Fit box.')
STRETCH_LABEL = _tr('Stretch')
STRETCH_TOOLTIP = _tr('Stretches the font horizontally, as a percentage of its normal width')
STRETCH_BITMAP_TOOLTIP = _tr('Stretch is unavailable for bitmap fonts, which cannot be stretched')
STRETCH_AUTO = _tr('auto')
PERCENT_SUFFIX = _tr('%')
PREVIEW_LEGEND = _tr('Outline = text box.\nTurns red when the text does not fit.')
PREVIEW_FITS = _tr('fits box')
PREVIEW_OVERFLOWS = _tr('overflows')

ICON_PATH_BOLD = f'{RESOURCES_DIR}/icons/text/bold.svg'
ICON_PATH_ITALIC = f'{RESOURCES_DIR}/icons/text/italic.svg'
ICON_PATH_OVERLINE = f'{RESOURCES_DIR}/icons/text/overline.svg'
ICON_PATH_STRIKETHROUGH = f'{RESOURCES_DIR}/icons/text/strikethrough.svg'
ICON_PATH_UNDERLINE = f'{RESOURCES_DIR}/icons/text/underline.svg'
ICON_PATH_FIXED_PITCH = f'{RESOURCES_DIR}/icons/text/fixed_pitch.svg'
ICON_PATH_KERNING = f'{RESOURCES_DIR}/icons/text/kerning.svg'
ICON_PATH_BOUNDS_TO_TEXT = f'{RESOURCES_DIR}/icons/text/scale_bounds_to_text.svg'
ICON_PATH_TEXT_TO_BOUNDS = f'{RESOURCES_DIR}/icons/text/scale_text_to_bounds.svg'
ICON_PATH_LEFT_ALIGN = f'{RESOURCES_DIR}/icons/text/left.svg'
ICON_PATH_RIGHT_ALIGN = f'{RESOURCES_DIR}/icons/text/right.svg'
ICON_PATH_CENTER_ALIGN = f'{RESOURCES_DIR}/icons/text/center.svg'

MAX_FONT_SIZE = 1000
MAX_STRETCH = 4000
DEFAULT_STRETCH = 100
UNIT_PX = 'px'
UNIT_PT = 'pt'
_ALIGNMENTS = {
    'left': Qt.AlignmentFlag.AlignLeft,
    'center': Qt.AlignmentFlag.AlignHCenter,
    'right': Qt.AlignmentFlag.AlignRight,
}
# Lines of text the text box shows at its smallest, and rows the font list shows at its smallest:
TEXT_BOX_MIN_LINES = 3
FONT_LIST_MIN_ROWS = 4
MIN_FONT_COMBO_CHARACTERS = 10
SECTION_SPACING = 10
ICON_SIZE = 16
FREE_ICON_LINE_WIDTH = 1.5

# The planned items, in placement order:
COLUMNS_ITEM = FitItem(REQUIRED, 2)
FONT_ITEM = FitItem(REQUIRED, 2)
STYLE_ITEM = FitItem(REQUIRED, 2)
# The Gradient section opens when its form is placed, and collapses to its header when the item is left out:
GRADIENT_ITEM = FitItem(1)
PREVIEW_ITEM = FitItem(2)
ADVANCED_ITEM = FitItem(3)
HEADERS_ITEM = FitItem(4)
# Forms of the columns item, which only a side panel uses:
TWO_COLUMNS = 0
ONE_COLUMN = 1
# Forms of the font item:
FONT_LIST = 0
FONT_COMBO = 1
# Forms of the style item:
ROOMY = 0
COMPACT = 1
# The text and fill switch values:
PAINT_NONE = 'none'
PAINT_COLOR = 'color'
PAINT_GRADIENT = 'gradient'
# The gradient targets, saved in `Cache.TEXT_TOOL_GRADIENT_TARGET`:
GRADIENT_TARGET_TEXT = 'TEXT'
GRADIENT_TARGET_BACKGROUND = 'BACKGROUND'


def _font_size(font: QFont) -> tuple[int, str]:
    """Returns a font's size and its unit: pixels if it has a pixel size, points otherwise."""
    if font.pixelSize() > 0:
        return font.pixelSize(), UNIT_PX
    return max(font.pointSize(), 1), UNIT_PT


def _free_box_icon(color: QColor) -> QIcon:
    """Draws the Free box fit icon: an empty box."""
    pixmap = QPixmap(ICON_SIZE * 2, ICON_SIZE * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, FREE_ICON_LINE_WIDTH * 2))
    inset = ICON_SIZE / 2
    painter.drawRect(QRectF(inset, inset, ICON_SIZE, ICON_SIZE))
    painter.end()
    return QIcon(pixmap)


def gradient_key(target: str) -> str:
    """Returns the `Cache` key holding a gradient target's shared gradient."""
    return Cache.GRADIENT_SECONDARY if target == GRADIENT_TARGET_BACKGROUND else Cache.GRADIENT


def frozen_gradient(cache: Cache, serialized: str) -> Gradient:
    """Returns a serialized shared gradient with the color pair's current colors fixed in its stops, as a text rect
    stores it."""
    return Gradient.deserialize(serialized).frozen(color_controller.foreground(cache),
                                                   color_controller.background(cache))


def _paint_icon(paint: str, color: QColor) -> QIcon:
    """Draws a text or fill switch icon: a crossed-out box for none, a filled box for color, and a box fading from
    `color` to clear for gradient."""
    pixmap = QPixmap(ICON_SIZE * 2, ICON_SIZE * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    inset = ICON_SIZE / 2
    box = QRectF(inset, inset, ICON_SIZE, ICON_SIZE)
    if paint == PAINT_COLOR:
        painter.fillRect(box, color)
    elif paint == PAINT_GRADIENT:
        gradient = QLinearGradient(box.topLeft(), box.topRight())
        gradient.setColorAt(0.0, color)
        gradient.setColorAt(1.0, QColor(Qt.GlobalColor.transparent))
        painter.fillRect(box, gradient)
    painter.setPen(QPen(color, FREE_ICON_LINE_WIDTH * 2))
    painter.drawRect(box)
    if paint == PAINT_NONE:
        painter.drawLine(box.bottomLeft(), box.topRight())
    painter.end()
    return QIcon(pixmap)


class TextToolPanel(FitToolPanel):
    """Text tool control panel. Sets the text, font, style, colors, box fit, and the text layer's position and size.

    Without a host that calls `set_fit_space`, the panel plans for its own size when resized.
    """

    text_rect_changed = Signal(TextRect)
    offset_changed = Signal(QPoint)
    # Emitted after the controls show new values, for the section summaries:
    _values_shown = Signal()

    def __init__(self, undo_stack: UndoStack, hotkey_filter: HotkeyFilter, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._undo_stack = UndoStackRef(undo_stack)
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self._text_rect = TextRect()
        self._text_rect.font = QApplication.font()
        self._offset = QPoint()
        # Set while the controls show the text rect, so the cache changes that causes don't edit it:
        self._showing_values = False

        # Text box:
        self._text_box = PlainTextEdit(self)
        set_help_id(self._text_box, HelpIds.TOOL_TEXT_CONTENT)
        self._text_box.setPlaceholderText(TEXT_INPUT_PLACEHOLDER)
        self._text_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._text_box.valueChanged.connect(self._text_changed)
        self._text_box.focus_lost.connect(self._end_text_gesture)

        self._build_font_section()
        self._build_style_section()
        self._build_gradient_section()
        self._build_position_section()
        self._build_advanced_section()
        self._build_preview_section()

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(SECTION_SPACING)
        self._sections = (self._font_section, self._style_section, self._gradient_section, self._position_section,
                          self._advanced_section, self._preview_section)
        for section in (self._font_section, self._style_section, self._gradient_section, self._position_section,
                        self._advanced_section):
            self._packer.watch(section)

        cache.connect(self, Cache.LAST_BRUSH_COLOR, self._text_color_changed)
        cache.connect(self, Cache.TEXT_BACKGROUND_COLOR, self._background_color_changed)
        for key in (Cache.GRADIENT, Cache.GRADIENT_SECONDARY, Cache.LAST_BRUSH_COLOR, Cache.BACKGROUND_COLOR):
            cache.connect(self._gradient_section, key, self._shared_gradient_changed)
        cache.connect(self._gradient_section, Cache.TEXT_TOOL_GRADIENT_TARGET,
                      lambda _: self._update_gradient_section())
        self._text_rect.text_color = self._text_color_button.color
        self._text_rect.background_color = self._background_color_button.color
        serialized_text = cache.get(Cache.TEXT_TOOL_PARAMS)
        if len(serialized_text) > 0:
            try:
                self._text_rect = TextRect.deserialize(serialized_text)
            except (KeyError, AssertionError):
                serialized_text = ''
        if len(serialized_text) == 0:
            cache.set(Cache.TEXT_TOOL_PARAMS, self._text_rect.serialize(True))

        def _key_predicate() -> bool:
            return self.isVisible() and self.isEnabled()
        key_filter = hotkey_filter
        bind_step_keys(self._geometry, key_filter, key_config, _key_predicate)
        for key, sign in ((KeyConfig.ROTATE_CCW_KEY, -1), (KeyConfig.ROTATE_CW_KEY, 1)):
            def _step_size(direction=sign) -> bool:
                if not _key_predicate():
                    return False
                self._size_field.set_value(self._size_field.value() + direction)
                return True
            key_filter.register_config_keybinding(f'_TextToolPanel_{id(self)}_size_{key}', _step_size, key)
        self._size_field.setToolTip(keys_tooltip(SIZE_TOOLTIP, key_config.get(KeyConfig.ROTATE_CCW_KEY),
                                                 key_config.get(KeyConfig.ROTATE_CW_KEY)))

        # The stored text rect isn't a layer the user activated, so it leaves the shared gradients alone:
        self._show_values(write_shared=False)
        self._planner = FitPlanner([COLUMNS_ITEM, FONT_ITEM, STYLE_ITEM, GRADIENT_ITEM, PREVIEW_ITEM, ADVANCED_ITEM,
                                    HEADERS_ITEM], self._apply_fit, self._measure_fit, finish=self._plan_finished)
        self._apply_fit(Orientation.SIDE, (ONE_COLUMN, FONT_LIST, ROOMY, 0, 0, 0, 0))

    # -----------------------------------------------------------------------------------------------------------------
    # Controls
    # -----------------------------------------------------------------------------------------------------------------

    def _build_font_section(self) -> None:
        self._font_filter = QLineEdit(self)
        set_help_id(self._font_filter, HelpIds.TOOL_TEXT_FONT)
        self._font_filter.setPlaceholderText(FONT_FILTER_PLACEHOLDER)
        self._font_filter.setClearButtonEnabled(True)
        self._font_filter.textChanged.connect(self._filter_fonts)
        self._font_list = QListWidget(self)
        set_help_id(self._font_list, HelpIds.TOOL_TEXT_FONT)
        self._font_list.setToolTip(FONT_LIST_TOOLTIP)
        self._font_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._font_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        for family in self._font_families():
            self._font_list.addItem(family)
            item = self._font_list.item(self._font_list.count() - 1)
            item.setFont(QFont(family))
            item.setToolTip(family)
        frame = self._font_list.frameWidth() * 2
        self._font_list.setMinimumHeight(self._font_list.fontMetrics().height() * FONT_LIST_MIN_ROWS + frame)
        self._font_list.currentTextChanged.connect(self._font_family_selected)

        self._font_combo = QComboBox(self)
        set_help_id(self._font_combo, HelpIds.TOOL_TEXT_FONT)
        self._font_combo.setToolTip(FONT_LIST_TOOLTIP)
        self._font_combo.setModel(self._font_list.model())
        self._font_combo.setEditable(True)
        self._font_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._font_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._font_combo.setMinimumContentsLength(MIN_FONT_COMBO_CHARACTERS)
        self._font_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        completer = QCompleter(self._font_list.model(), self._font_combo)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._font_combo.setCompleter(completer)
        self._font_combo.currentIndexChanged.connect(self._font_combo_changed)
        line_edit = self._font_combo.lineEdit()
        assert line_edit is not None
        # The combo sizes its field to fit inside its own frame:
        line_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        line_edit.editingFinished.connect(self._restore_font_combo_text)

        self._size_field = SliderField(SIZE_LABEL, 12, 1, MAX_FONT_SIZE, suffix=PIXEL_SUFFIX, parent=self)
        self._size_field.valueChanged.connect(self._size_changed)
        self._size_unit = SegmentedControl([Segment(UNIT_PX, UNIT_PIXELS, tooltip=UNIT_PIXELS_TOOLTIP),
                                            Segment(UNIT_PT, UNIT_POINTS, tooltip=UNIT_POINTS_TOOLTIP)],
                                           DisplayMode.LABEL, parent=self)
        self._size_unit.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._size_unit.valueChanged.connect(self._unit_changed)

        self._font_body = QWidget(self)
        self._font_layout = self._body_grid(self._font_body)
        self._font_section = PanelSection(FONT_SECTION_TITLE, self._font_body, parent=self)
        self._font_section.bind_summary(self._font_summary, self._values_shown)

    def _font_families(self) -> list[str]:
        """Adds the fonts under `AppConfig.ADDED_FONT_DIR` to the font database, then returns every scalable public
        family."""
        custom_font_dir = self._app_config().get(AppConfig.ADDED_FONT_DIR)
        if os.path.isdir(custom_font_dir):
            scan_dirs = [custom_font_dir]
            while len(scan_dirs) > 0:
                scan_dir = scan_dirs.pop(0)
                for file_path in os.listdir(scan_dir):
                    full_path = os.path.join(scan_dir, file_path)
                    if os.path.isdir(full_path):
                        scan_dirs.append(full_path)
                    else:
                        QFontDatabase.addApplicationFont(full_path)
        return [family for family in QFontDatabase.families() if QFontDatabase.isScalable(family)
                and not QFontDatabase.isPrivateFamily(family)]

    def _toggle_button(self, label: str, icon_path: str, getter: Callable[[QFont], bool],
                       setter: Callable[[QFont, bool], None]) -> QToolButton:
        button = QToolButton(self)
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setIcon(QIcon(icon_path))
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setFixedSize(FIELD_HEIGHT, FIELD_HEIGHT)
        button.setToolTip(label)
        button.setAccessibleName(label)
        set_help_id(button, HelpIds.TOOL_TEXT_FONT_STYLE)

        def _toggled(checked: bool) -> None:
            font = self._text_rect.font
            if getter(font) != checked:
                setter(font, checked)
                self._text_rect.font = font
                self._changed()

        button.toggled.connect(_toggled)
        self._font_toggles.append((button, getter))
        return button

    def _build_style_section(self) -> None:
        self._font_toggles: list[tuple[QToolButton, Callable[[QFont], bool]]] = []
        self._bold_button = self._toggle_button(BOLD_LABEL, ICON_PATH_BOLD, QFont.bold, QFont.setBold)
        self._italic_button = self._toggle_button(ITALIC_LABEL, ICON_PATH_ITALIC, QFont.italic, QFont.setItalic)
        self._underline_button = self._toggle_button(UNDERLINE_LABEL, ICON_PATH_UNDERLINE, QFont.underline,
                                                     QFont.setUnderline)
        self._strikethrough_button = self._toggle_button(STRIKETHROUGH_LABEL, ICON_PATH_STRIKETHROUGH,
                                                         QFont.strikeOut, QFont.setStrikeOut)
        self._style_toggles = (self._bold_button, self._italic_button, self._underline_button,
                               self._strikethrough_button)
        self._alignment_control = SegmentedControl(
            [Segment('left', ALIGN_LEFT_LABEL, ICON_PATH_LEFT_ALIGN),
             Segment('center', ALIGN_CENTER_LABEL, ICON_PATH_CENTER_ALIGN),
             Segment('right', ALIGN_RIGHT_LABEL, ICON_PATH_RIGHT_ALIGN)], DisplayMode.ICON, parent=self)
        self._alignment_control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._alignment_control.valueChanged.connect(self._alignment_changed)

        self._text_color_label = QLabel(TEXT_COLOR_LABEL, self)
        self._text_color_button = self._swatch(Cache.LAST_BRUSH_COLOR, TEXT_COLOR_TOOLTIP)
        self._text_color_label.setBuddy(self._text_color_button)
        self._text_gradient_swatch = self._gradient_source_swatch(GRADIENT_TARGET_TEXT)
        self._text_paint_control = self._paint_control((PAINT_COLOR, PAINT_COLOR_LABEL, TEXT_PAINT_COLOR_TOOLTIP),
                                                       (PAINT_GRADIENT, PAINT_GRADIENT_LABEL,
                                                        TEXT_PAINT_GRADIENT_TOOLTIP))
        self._text_paint_control.valueChanged.connect(self._text_paint_chosen)
        self._background_color_label = QLabel(BACKGROUND_COLOR_LABEL, self)
        self._background_color_button = self._swatch(Cache.TEXT_BACKGROUND_COLOR, BACKGROUND_COLOR_TOOLTIP)
        set_help_id(self._background_color_button, HelpIds.TOOL_TEXT_BACKGROUND_COLOR)
        self._background_color_label.setBuddy(self._background_color_button)
        self._background_gradient_swatch = self._gradient_source_swatch(GRADIENT_TARGET_BACKGROUND)
        # Shows the current background color as its icon, so the button reads as "paste this color in":
        self._use_background_button = QToolButton(self)
        set_help_id(self._use_background_button, HelpIds.TOOL_TEXT_BACKGROUND_COLOR)
        self._use_background_button.setToolTip(USE_BACKGROUND_COLOR_TOOLTIP)
        self._use_background_button.setAccessibleName(USE_BACKGROUND_COLOR_LABEL)
        self._use_background_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._use_background_button.setIconSize(QSize(SMALL_ICON_SIZE, SMALL_ICON_SIZE))
        self._update_use_background_icon()
        self._cache().connect(self, Cache.BACKGROUND_COLOR, lambda *_: self._update_use_background_icon())
        cache_ref = self._cache
        self._use_background_button.clicked.connect(
            lambda: cache_ref().set_color(Cache.TEXT_BACKGROUND_COLOR, color_controller.background(cache_ref())))
        self._fill_control = self._paint_control((PAINT_NONE, FILL_NONE_LABEL, FILL_NONE_TOOLTIP),
                                                 (PAINT_COLOR, PAINT_COLOR_LABEL, FILL_COLOR_TOOLTIP),
                                                 (PAINT_GRADIENT, PAINT_GRADIENT_LABEL, FILL_GRADIENT_TOOLTIP))
        self._fill_control.valueChanged.connect(self._fill_chosen)

        self._box_fit_label = QLabel(BOX_FIT_LABEL, self)
        self._box_fit_control = SegmentedControl(
            [Segment(SCALE_MODE_NONE, BOX_FIT_FREE, _free_box_icon(self.palette().color(QPalette.ColorRole.Text)),
                     BOX_FIT_FREE_TOOLTIP),
             Segment(SCALE_MODE_TEXT_TO_BOUNDS, BOX_FIT_FONT, ICON_PATH_TEXT_TO_BOUNDS, BOX_FIT_FONT_TOOLTIP),
             Segment(SCALE_MODE_BOUNDS_TO_TEXT, BOX_FIT_BOX, ICON_PATH_BOUNDS_TO_TEXT, BOX_FIT_BOX_TOOLTIP)],
            DisplayMode.LABEL, parent=self)
        self._box_fit_label.setBuddy(self._box_fit_control)
        self._box_fit_control.valueChanged.connect(self._box_fit_changed)
        self._overflow_badge = QLabel(OVERFLOW_BADGE, self)
        self._overflow_badge.setToolTip(OVERFLOW_TOOLTIP)
        badge_font = QFont(self._overflow_badge.font())
        badge_font.setBold(True)
        self._overflow_badge.setFont(badge_font)
        self._update_badge_color()
        self._overflow_badge.setVisible(False)

        self._style_body = QWidget(self)
        self._style_layout = self._body_grid(self._style_body)
        # Rows of the Style grid that hold several controls in one cell, refilled by each arrangement:
        self._row_layouts = tuple(QHBoxLayout() for _ in range(3))
        for row_layout in self._row_layouts:
            row_layout.setContentsMargins(0, 0, 0, 0)
        self._style_section = PanelSection(STYLE_SECTION_TITLE, self._style_body, parent=self)
        self._style_section.bind_summary(self._style_summary, self._values_shown)

    def _paint_control(self, *options: tuple[str, str, str]) -> SegmentedControl:
        """Returns an icon-only switch over paint choices, each a value, a label and a tooltip."""
        color = self.palette().color(QPalette.ColorRole.Text)
        control = SegmentedControl([Segment(value, label, _paint_icon(value, color), tooltip)
                                    for value, label, tooltip in options], DisplayMode.ICON, parent=self)
        control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return control

    def _gradient_source_swatch(self, target: str) -> GradientSourceSwatch:
        """Returns a target's gradient preview, which points the Gradient section at the target when clicked."""
        swatch = GradientSourceSwatch(self._cache(), gradient_key(target), self)
        swatch.clicked.connect(lambda: self._gradient_swatch_clicked(target))
        return swatch

    def _build_gradient_section(self) -> None:
        targets = (GradientTarget(GRADIENT_TARGET_TEXT, TEXT_COLOR_LABEL, gradient_key(GRADIENT_TARGET_TEXT)),
                   GradientTarget(GRADIENT_TARGET_BACKGROUND, BACKGROUND_COLOR_LABEL,
                                  gradient_key(GRADIENT_TARGET_BACKGROUND)))
        self._gradient = GradientTargetSection(self._app_config(), self._cache(), targets,
                                               Cache.TEXT_TOOL_GRADIENT_TARGET, GRADIENT_TARGET_TOOLTIP, self)
        self._gradient_section = self._gradient.section
        self._add_popover_section(self._gradient_section)

    def _update_use_background_icon(self) -> None:
        self._use_background_button.setIcon(get_color_icon(color_controller.background(self._cache())))

    def _swatch(self, key: str, tooltip: str) -> ColorButton:
        button = ColorButton(self._app_config(), self._cache(), key, self)
        button.setText('')
        button.setToolTip(tooltip)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return button

    def _build_position_section(self) -> None:
        self._geometry = GeometryBlock(parent=self)
        self._geometry.valueChanged.connect(self._geometry_changed)
        self._position_section = PanelSection(POSITION_SECTION_TITLE, self._geometry, parent=self)
        self._position_section.bind_summary(self._geometry.summary_text, self._values_shown,
                                            self._geometry.valueChanged)

    def _build_advanced_section(self) -> None:
        self._stretch_field = NumberField(STRETCH_LABEL, DEFAULT_STRETCH, 0, MAX_STRETCH, suffix=PERCENT_SUFFIX,
                                          zero_text=STRETCH_AUTO, parent=self)
        self._stretch_field.valueChanged.connect(self._stretch_changed)
        self._overline_button = self._toggle_button(OVERLINE_LABEL, ICON_PATH_OVERLINE, QFont.overline,
                                                    QFont.setOverline)
        self._fixed_pitch_button = self._toggle_button(FIXED_PITCH_LABEL, ICON_PATH_FIXED_PITCH, QFont.fixedPitch,
                                                       QFont.setFixedPitch)
        self._kerning_button = self._toggle_button(KERNING_LABEL, ICON_PATH_KERNING, QFont.kerning,
                                                   QFont.setKerning)
        self._advanced_toggles = (self._overline_button, self._fixed_pitch_button, self._kerning_button)
        body = QWidget(self)
        layout = self._body_grid(body)
        layout.addWidget(self._stretch_field, 0, 0, 1, len(self._advanced_toggles) + 1)
        for column, button in enumerate(self._advanced_toggles):
            layout.addWidget(button, 1, column)
        layout.setColumnStretch(len(self._advanced_toggles), 1)
        self._advanced_section = PanelSection(ADVANCED_SECTION_TITLE, body, expanded=False, parent=self)
        self._advanced_section.bind_summary(self._advanced_summary, self._values_shown)

    def _build_preview_section(self) -> None:
        self._preview = TextPreview(self)
        self._preview_legend = QLabel(PREVIEW_LEGEND, self)
        legend_palette = QPalette(self._preview_legend.palette())
        legend_palette.setColor(QPalette.ColorRole.WindowText,
                                self.palette().color(QPalette.ColorRole.PlaceholderText))
        self._preview_legend.setPalette(legend_palette)
        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._preview, stretch=1)
        layout.addWidget(self._preview_legend)
        self._preview_section = PanelSection(PREVIEW_SECTION_TITLE, body, parent=self)
        self._preview_section.bind_summary(self._preview_summary, self._values_shown)

    # -----------------------------------------------------------------------------------------------------------------
    # Access
    # -----------------------------------------------------------------------------------------------------------------

    @property
    def text_box(self) -> PlainTextEdit:
        """The text input field."""
        return self._text_box

    @property
    def geometry_block(self) -> GeometryBlock:
        """The X, Y, W and H fields."""
        return self._geometry

    @property
    def font_filter(self) -> QLineEdit:
        """The field that filters the font list."""
        return self._font_filter

    @property
    def font_list(self) -> QListWidget:
        """The font family list."""
        return self._font_list

    @property
    def font_combo(self) -> QComboBox:
        """The font family combo, the font list's smaller form."""
        return self._font_combo

    @property
    def box_fit_control(self) -> SegmentedControl:
        """The Free / Fit font / Fit box choice."""
        return self._box_fit_control

    @property
    def text_paint_control(self) -> SegmentedControl:
        """The text's Color | Gradient switch."""
        return self._text_paint_control

    @property
    def fill_control(self) -> SegmentedControl:
        """The background's None | Color | Gradient fill switch."""
        return self._fill_control

    @property
    def gradient_section(self) -> PanelSection:
        """The Gradient section, shown while the text or the background uses a gradient."""
        return self._gradient_section

    @property
    def gradient_editor(self) -> GradientEditor:
        """The gradient editor, in the Gradient section."""
        return self._gradient.editor

    @property
    def gradient_target_control(self) -> SegmentedControl:
        """The Text | Background switch, shown while both use a gradient."""
        return self._gradient.target_control

    def gradient_source_swatch(self, target: str) -> GradientSourceSwatch:
        """The gradient preview in a target's Style row, shown while that target uses a gradient."""
        return self._text_gradient_swatch if target == GRADIENT_TARGET_TEXT else self._background_gradient_swatch

    @property
    def overflow_badge(self) -> QLabel:
        """The badge that shows while the text overflows its box."""
        return self._overflow_badge

    @property
    def preview_section(self) -> PanelSection:
        """The preview's section."""
        return self._preview_section

    @property
    def advanced_section(self) -> PanelSection:
        """The Advanced section."""
        return self._advanced_section

    def focus_text_input(self) -> None:
        """Pass keyboard focus to the text input field."""
        if not self._text_box.hasFocus():
            self._text_box.setFocus()

    def set_image_size(self, size: QSize) -> None:
        """Sets the image size the position and size fields scrub over."""
        self._geometry.set_image_size(size)

    @property
    def offset(self) -> QPoint:
        """Accesses the text layer offset."""
        return QPoint(self._offset)

    @offset.setter
    def offset(self, new_offset: QPoint) -> None:
        self._geometry.set_values(**{X: new_offset.x(), Y: new_offset.y()})
        if self._offset != new_offset:
            self._offset = QPoint(new_offset)
            self.offset_changed.emit(new_offset)

    @property
    def text_rect(self) -> TextRect:
        """Returns the full set of text drawing properties."""
        return TextRect(self._text_rect)

    @text_rect.setter
    def text_rect(self, new_params: TextRect) -> None:
        self._text_rect = TextRect(new_params)
        self._changed()

    # -----------------------------------------------------------------------------------------------------------------
    # Values
    # -----------------------------------------------------------------------------------------------------------------

    def _changed(self) -> None:
        """Shows the text rect, which auto scaling may have changed, then stores and sends it."""
        self._show_values()
        self._cache().set(Cache.TEXT_TOOL_PARAMS, self._text_rect.serialize(True))
        self.text_rect_changed.emit(TextRect(self._text_rect))

    def _show_values(self, write_shared: bool = True) -> None:
        """Sets every control from the text rect without sending changes back. With `write_shared`, first writes the
        text rect's gradients to the shared keys the editor edits."""
        self._showing_values = True
        try:
            self._show_values_unguarded(write_shared)
        finally:
            self._showing_values = False
        self._update_gradient_section()
        self._values_shown.emit()

    def _show_values_unguarded(self, write_shared: bool) -> None:
        text_rect = self._text_rect
        if write_shared:
            self._write_shared_gradients()
        if self._text_box.value() != text_rect.text:
            with signals_blocked(self._text_box):
                self._text_box.setPlainText(text_rect.text)
        font = text_rect.font
        items = self._font_list.findItems(font.family(), Qt.MatchFlag.MatchExactly)
        if len(items) > 0 and self._font_list.currentItem() is not items[0]:
            with signals_blocked(self._font_list):
                self._font_list.setCurrentItem(items[0])
            self._font_list.scrollToItem(items[0])
        with signals_blocked(self._font_combo):
            self._font_combo.setCurrentIndex(self._font_list.currentRow())
        size, unit = _font_size(font)
        with signals_blocked(self._size_unit):
            self._size_unit.set_value(unit)
        with signals_blocked(self._size_field):
            self._size_field.set_suffix(PIXEL_SUFFIX if unit == UNIT_PX else POINT_SUFFIX)
            self._size_field.set_value(size)
        for button, getter in self._font_toggles:
            with signals_blocked(button):
                button.setChecked(getter(font))
        alignment = next((name for name, flag in _ALIGNMENTS.items() if flag == text_rect.text_alignment), 'left')
        with signals_blocked(self._alignment_control):
            self._alignment_control.set_value(alignment)
        text_paint = self._text_paint()
        fill = self._fill()
        with signals_blocked(self._text_paint_control):
            self._text_paint_control.set_value(text_paint)
        with signals_blocked(self._fill_control):
            self._fill_control.set_value(fill)
        self._text_color_button.setVisible(text_paint != PAINT_GRADIENT)
        self._text_gradient_swatch.setVisible(text_paint == PAINT_GRADIENT)
        self._background_color_button.setVisible(fill != PAINT_GRADIENT)
        self._use_background_button.setVisible(fill != PAINT_GRADIENT)
        self._background_gradient_swatch.setVisible(fill == PAINT_GRADIENT)
        if text_rect.scale_text_to_bounds:
            box_fit = SCALE_MODE_TEXT_TO_BOUNDS
        elif text_rect.scale_bounds_to_text:
            box_fit = SCALE_MODE_BOUNDS_TO_TEXT
        else:
            box_fit = SCALE_MODE_NONE
        with signals_blocked(self._box_fit_control):
            self._box_fit_control.set_value(box_fit)
        self._text_color_button.color = text_rect.text_color
        self._background_color_button.color = text_rect.background_color
        self._geometry.set_values(**{WIDTH: text_rect.size.width(), HEIGHT: text_rect.size.height()})
        with signals_blocked(self._stretch_field):
            self._stretch_field.set_value(font.stretch() if font.stretch() != 0 else DEFAULT_STRETCH)
        bitmap = QFontDatabase.isBitmapScalable(font.family())
        self._stretch_field.setEnabled(not bitmap)
        self._stretch_field.setToolTip(STRETCH_BITMAP_TOOLTIP if bitmap else STRETCH_TOOLTIP)
        self._preview.set_text_rect(text_rect)
        overflows = text_overflows(text_rect)
        if overflows != self._overflow_badge.isVisibleTo(self._style_body):
            self._overflow_badge.setVisible(overflows)
            self._refit()

    def _end_text_gesture(self) -> None:
        self._undo_stack().end_gesture()

    def _text_changed(self, text: str) -> None:
        if self._text_rect.text != text:
            self._text_rect.text = text
            self._changed()

    def _font_family_selected(self, family: str) -> None:
        font = self._text_rect.font
        if family != '' and font.family() != family:
            font.setFamily(family)
            self._text_rect.font = font
            self._changed()

    def _font_combo_changed(self, index: int) -> None:
        item = self._font_list.item(index)
        if item is not None:
            self._font_family_selected(item.text())

    def _restore_font_combo_text(self) -> None:
        """Puts the selected family back in the combo's field after typing that matched none."""
        if self._font_combo.currentText() != self._text_rect.font.family():
            with signals_blocked(self._font_combo):
                self._font_combo.setCurrentIndex(self._font_list.currentRow())

    def _filter_fonts(self, text: str) -> None:
        """Shows only the font families that contain the filter text, ignoring case."""
        filter_text = text.strip().casefold()
        for row in range(self._font_list.count()):
            item = self._font_list.item(row)
            item.setHidden(filter_text not in item.text().casefold())

    def _size_changed(self, size: int | float) -> None:
        font = self._text_rect.font
        if self._size_unit.value() == UNIT_PT:
            font.setPointSize(int(size))
        else:
            font.setPixelSize(int(size))
        if _font_size(font) != _font_size(self._text_rect.font):
            self._text_rect.font = font
            self._changed()

    def _unit_changed(self, _unit: str) -> None:
        self._size_changed(self._size_field.value())

    def _alignment_changed(self, name: str) -> None:
        alignment = _ALIGNMENTS[name]
        if self._text_rect.text_alignment != alignment:
            self._text_rect.text_alignment = alignment
            self._changed()

    def _text_color_changed(self, color_str: str) -> None:
        color = QColor(color_str)
        if color.isValid() and self._text_rect.text_color != color:
            self._text_rect.text_color = color
            self._changed()

    def _background_color_changed(self, color_str: str) -> None:
        color = QColor(color_str)
        if color.isValid() and self._text_rect.background_color != color:
            self._text_rect.background_color = color
            self._changed()

    def _text_paint(self) -> str:
        """Returns the text switch's value for the text rect."""
        return PAINT_COLOR if self._text_rect.text_gradient is None else PAINT_GRADIENT

    def _fill(self) -> str:
        """Returns the fill switch's value for the text rect."""
        if not self._text_rect.fill_background:
            return PAINT_NONE
        return PAINT_COLOR if self._text_rect.background_gradient is None else PAINT_GRADIENT

    def _frozen_shared_gradient(self, target: str) -> Gradient:
        cache = self._cache()
        return frozen_gradient(cache, cache.get(gradient_key(target)))

    def _write_shared_gradients(self) -> None:
        """Writes each gradient the text rect uses to its target's shared key, unless the key already paints the
        same."""
        cache = self._cache()
        for target, gradient in ((GRADIENT_TARGET_TEXT, self._text_rect.text_gradient),
                                 (GRADIENT_TARGET_BACKGROUND, self._text_rect.background_gradient
                                  if self._text_rect.fill_background else None)):
            if gradient is not None and self._frozen_shared_gradient(target) != gradient:
                cache.set(gradient_key(target), gradient.serialize())

    def _shared_gradient_changed(self, _value: str) -> None:
        """Copies the shared gradients into the text rect for the targets that use them, then updates the section."""
        if not self._showing_values:
            changed = False
            if self._text_rect.text_gradient is not None:
                gradient = self._frozen_shared_gradient(GRADIENT_TARGET_TEXT)
                if gradient != self._text_rect.text_gradient:
                    self._text_rect.text_gradient = gradient
                    changed = True
            if self._fill() == PAINT_GRADIENT:
                gradient = self._frozen_shared_gradient(GRADIENT_TARGET_BACKGROUND)
                if gradient != self._text_rect.background_gradient:
                    self._text_rect.background_gradient = gradient
                    changed = True
            if changed:
                self._changed()
                return
        self._update_gradient_section()

    def _text_paint_chosen(self, paint: str) -> None:
        if paint == self._text_paint():
            return
        if paint == PAINT_GRADIENT:
            self._cache().set(Cache.TEXT_TOOL_GRADIENT_TARGET, GRADIENT_TARGET_TEXT)
            self._text_rect.text_gradient = self._frozen_shared_gradient(GRADIENT_TARGET_TEXT)
        else:
            self._text_rect.text_gradient = None
        self._changed()

    def _fill_chosen(self, fill: str) -> None:
        if fill == self._fill():
            return
        if fill == PAINT_GRADIENT:
            self._cache().set(Cache.TEXT_TOOL_GRADIENT_TARGET, GRADIENT_TARGET_BACKGROUND)
            self._text_rect.background_gradient = self._frozen_shared_gradient(GRADIENT_TARGET_BACKGROUND)
        else:
            self._text_rect.background_gradient = None
        self._text_rect.fill_background = fill != PAINT_NONE
        self._changed()

    def _gradient_swatch_clicked(self, target: str) -> None:
        """Points the editor at a target, and shows the editor if its section is collapsed."""
        self._gradient.select(target)
        self._reveal_section(self._gradient_section)

    def _gradient_target(self) -> Optional[str]:
        """Returns the target the editor edits: the saved target while both use a gradient, the one that does if only
        one does, or None if neither does."""
        text = self._text_paint() == PAINT_GRADIENT
        background = self._fill() == PAINT_GRADIENT
        if text and background:
            return self._gradient.saved_target()
        if background:
            return GRADIENT_TARGET_BACKGROUND
        return GRADIENT_TARGET_TEXT if text else None

    def _update_gradient_section(self) -> None:
        """Shows the Gradient section while a target uses a gradient, with the switch while both do, pointed at the
        target."""
        both = self._text_paint() == PAINT_GRADIENT and self._fill() == PAINT_GRADIENT
        if self._gradient.show_target(self._gradient_target(), both):
            self._refit()

    def _box_fit_changed(self, mode: str) -> None:
        self._text_rect.scale_text_to_bounds = mode == SCALE_MODE_TEXT_TO_BOUNDS
        self._text_rect.scale_bounds_to_text = mode == SCALE_MODE_BOUNDS_TO_TEXT
        self._changed()

    def _geometry_changed(self, name: str, value: int | float) -> None:
        if name == X and value != self._offset.x():
            self.offset = QPoint(int(value), self._offset.y())
        elif name == Y and value != self._offset.y():
            self.offset = QPoint(self._offset.x(), int(value))
        elif name in (WIDTH, HEIGHT):
            size = self._text_rect.size
            if name == WIDTH:
                size.setWidth(int(value))
            else:
                size.setHeight(int(value))
            if size != self._text_rect.size:
                self._text_rect.size = size
                self._changed()

    def _stretch_changed(self, stretch: int | float) -> None:
        font = self._text_rect.font
        if int(stretch) != font.stretch():
            font.setStretch(int(stretch))
            self._text_rect.font = font
            self._changed()

    def _font_summary(self) -> str:
        return FONT_SUMMARY.format(family=self._text_rect.font.family(), size=self._size_field.value_text())

    def _style_summary(self) -> str:
        parts = [button.toolTip() for button in self._style_toggles if button.isChecked()]
        parts += [segment.label for segment in self._alignment_control.segments
                  if segment.value == self._alignment_control.value()]
        return join_display_list(parts)

    def _advanced_summary(self) -> str:
        return join_display_list([self._stretch_field.value_text()]
                                 + [button.toolTip() for button in self._advanced_toggles if button.isChecked()])

    def _preview_summary(self) -> str:
        return PREVIEW_OVERFLOWS if text_overflows(self._text_rect) else PREVIEW_FITS

    def _update_badge_color(self) -> None:
        signal = signal_color()
        badge_palette = QPalette(self.palette())
        badge_palette.setColor(QPalette.ColorRole.WindowText,
                               signal if signal is not None else QColor(Qt.GlobalColor.red))
        self._overflow_badge.setPalette(badge_palette)

    def changeEvent(self, event: Optional[QEvent]) -> None:  # pylint: disable=invalid-name
        """Redraws the badge, the Free icon and the paint switch icons in the new colors after a palette change."""
        super().changeEvent(event)
        if event is not None and event.type() == QEvent.Type.PaletteChange:
            self._update_badge_color()
            color = self.palette().color(QPalette.ColorRole.Text)
            self._box_fit_control.set_segment_icon(SCALE_MODE_NONE, _free_box_icon(color))
            for control in (self._text_paint_control, self._fill_control):
                for segment in control.segments:
                    control.set_segment_icon(segment.value, _paint_icon(segment.value, color))

    # -----------------------------------------------------------------------------------------------------------------
    # Layout
    # -----------------------------------------------------------------------------------------------------------------

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        columns, font_form, style_form, gradient_form, preview, advanced, headers = placement
        self._orientation = orientation
        strip = orientation == Orientation.STRIP
        show_headers = not strip or headers is not None
        for section in self._sections:
            # The Gradient section's header opens its popover, so it always shows:
            section.set_header_visible(show_headers or section is self._gradient_section)
        self._gradient_section.set_forced_collapsed(gradient_form is None)
        # A collapsed section in a packed column is too narrow for a one-line summary:
        self._gradient_section.set_summary_below(strip)
        self._arrange_font(font_form == FONT_COMBO)
        self._arrange_style(style_form == COMPACT, strip)
        if advanced is None:
            self._grid.removeWidget(self._advanced_section)
            self._overflow_layout.addWidget(self._advanced_section)
            self._advanced_section.set_header_visible(False)
        else:
            self._overflow_layout.removeWidget(self._advanced_section)
        self._arrange_sections(strip, columns == TWO_COLUMNS and not strip, preview is not None, advanced is not None)
        # Moving between the overflow and the panel reparents the section, which hides it:
        self._advanced_section.show()
        self._preview_section.setVisible(preview is not None)

    def _arrange_font(self, combo: bool) -> None:
        """Puts the filter over the font list, or the font combo, then Size with its unit."""
        layout = self._font_layout
        clear_grid(layout, (self._font_filter, self._font_list, self._font_combo, self._size_field,
                             self._size_unit))
        if combo:
            layout.addWidget(self._font_combo, 0, 0, 1, 2)
        else:
            layout.addWidget(self._font_filter, 0, 0, 1, 2)
            layout.addWidget(self._font_list, 1, 0, 1, 2)
            layout.setRowStretch(1, 1)
        layout.addWidget(self._size_field, 2, 0)
        layout.addWidget(self._size_unit, 2, 1)
        layout.setColumnStretch(0, 1)
        for widget in (self._font_filter, self._font_list):
            widget.setVisible(not combo)
        self._font_combo.setVisible(combo)

    def _arrange_style(self, compact: bool, strip: bool) -> None:
        """Lays out the Style rows, after the toggles with alignment at the row's end.

        - Roomy: labeled Text, Background and Box fit rows, with the badge under Box fit.
        - Compact side: the Text row, the Background row, then the fill switch beside icon-only Box fit, and the badge
          under them. Each target's label follows its swatch.
        - Compact strip: the Text and Background rows' swatches, labels and buttons on one row, then the fill switch,
          icon-only Box fit and the badge. A strip plans by height, so this form has the fewest rows.
        """
        layout = self._style_layout
        text_widgets = (self._text_color_button, self._text_gradient_swatch)
        background_widgets = (self._background_color_button, self._background_gradient_swatch)
        widgets = (*self._style_toggles, self._alignment_control, self._text_color_label, *text_widgets,
                   self._text_paint_control, self._background_color_label, *background_widgets,
                   self._use_background_button, self._fill_control, self._box_fit_label, self._box_fit_control,
                   self._overflow_badge)
        clear_grid(layout, widgets)
        for row_layout in self._row_layouts:
            while row_layout.count() > 0:
                row_layout.takeAt(0)
            layout.removeItem(row_layout)
        self._box_fit_control.set_display_mode(DisplayMode.ICON if compact else DisplayMode.LABEL)
        self._box_fit_control.setSizePolicy(QSizePolicy.Policy.Fixed if compact else QSizePolicy.Policy.Expanding,
                                            QSizePolicy.Policy.Fixed)
        toggle_count = len(self._style_toggles)
        for column, button in enumerate(self._style_toggles):
            layout.addWidget(button, 0, column)
        # Columns: one per toggle, a spare column, then the column alignment ends the first row in:
        spare = toggle_count
        end = toggle_count + 1
        width = end + 1
        layout.addWidget(self._alignment_control, 0, end)
        rows = iter(self._row_layouts)
        if not compact:
            layout.addWidget(self._text_color_label, 1, 0, 1, 2)
            self._add_row(next(rows), 1, 2, width - 2, (*text_widgets, self._text_paint_control))
            layout.addWidget(self._background_color_label, 2, 0, 1, 2)
            self._add_row(next(rows), 2, 2, width - 2, (*background_widgets, self._use_background_button,
                                                      self._fill_control))
            layout.addWidget(self._box_fit_label, 3, 0, 1, 2)
            layout.addWidget(self._box_fit_control, 3, 2, 1, width - 2)
            layout.addWidget(self._overflow_badge, 4, 2, 1, width - 2)
        elif strip:
            self._add_row(next(rows), 1, 0, width, (*text_widgets, self._text_color_label, self._text_paint_control,
                                                    *background_widgets, self._background_color_label,
                                                    self._use_background_button))
            self._add_row(next(rows), 2, 0, width, (self._fill_control, self._box_fit_control, self._overflow_badge))
        else:
            self._add_row(next(rows), 1, 0, width, (*text_widgets, self._text_color_label, self._text_paint_control))
            self._add_row(next(rows), 2, 0, width, (*background_widgets, self._background_color_label,
                                                    self._use_background_button))
            self._add_row(next(rows), 3, 0, width, (self._fill_control, self._box_fit_control))
            layout.addWidget(self._overflow_badge, 4, 0, 1, width)
        layout.setColumnStretch(spare, 1)
        self._box_fit_label.setVisible(not compact)

    def _add_row(self, row_layout: QHBoxLayout, row: int, column: int, column_span: int,
                 widgets: tuple[QWidget, ...]) -> None:
        """Adds widgets side by side in one Style grid cell, followed by spare room. `row_layout` must be empty."""
        add_layout(self._style_layout, row_layout, row, column, 1, column_span)
        for widget in widgets:
            row_layout.addWidget(widget)
        row_layout.addStretch(1)

    def _arrange_sections(self, strip: bool, two_columns: bool, preview: bool, advanced: bool) -> None:
        """Places the text box and sections in strip columns, two side columns, or one, with spare room after them."""
        grid = self._grid
        if not strip:
            self._packer.release()
        self._packer.clear_grid(grid, (self._text_box, *self._sections))
        for widget in (self._text_box, *self._sections):
            self._cap_width(widget, strip)
        if strip:
            # Spare height goes to the preview, to the text box without one, and to the font list:
            grid.addWidget(self._text_box, 0, 0, 1 if preview else 2, 1)
            if preview:
                grid.addWidget(self._preview_section, 1, 0)
            packed = [self._font_section, self._style_section, self._gradient_section, self._position_section]
            if advanced:
                packed.append(self._advanced_section)
            used_columns = self._pack_grid_columns(grid, packed, 1, 2, (self._font_section,))
            grid.setRowStretch(1, 1)
        elif two_columns:
            top = Qt.AlignmentFlag.AlignTop
            grid.addWidget(self._text_box, 0, 0, 1, 1 if preview else 2)
            if preview:
                grid.addWidget(self._preview_section, 0, 1)
            grid.addWidget(self._font_section, 1, 0, top)
            grid.addWidget(self._style_section, 1, 1, top)
            grid.addWidget(self._position_section, 2, 0, top)
            # The right column holds Style, then Gradient while it shows, then Advanced:
            right_row = 2
            if not self._gradient_section.isHidden():
                grid.addWidget(self._gradient_section, right_row, 1, top)
                right_row += 1
            if advanced:
                grid.addWidget(self._advanced_section, right_row, 1, top)
                right_row += 1
            grid.setRowStretch(max(right_row, 3), 1)
            used_columns = 2
        else:
            widgets = [self._text_box, self._font_section, self._style_section, self._gradient_section,
                       self._position_section]
            if advanced:
                widgets.append(self._advanced_section)
            if preview:
                widgets.append(self._preview_section)
            for row, widget in enumerate(widgets):
                grid.addWidget(widget, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.setRowStretch(len(widgets), 1)
            used_columns = 1
        self._stretch_grid_columns(grid, used_columns, strip)
        frame = self._text_box.frameWidth() * 2 + int(self._text_box.document().documentMargin() * 2)
        self._text_box.setMinimumHeight(max(self._text_box.fontMetrics().lineSpacing() * TEXT_BOX_MIN_LINES + frame,
                                            self._text_box.minimumSizeHint().height()))
        self._text_box.setSizePolicy(QSizePolicy.Policy.Expanding,
                                     QSizePolicy.Policy.Expanding if strip else QSizePolicy.Policy.Preferred)
        self._text_box.setMaximumHeight(QWIDGETSIZE_MAX if strip
                                        else max(self._text_box.minimumHeight(), self._text_box.sizeHint().height()))
        self._font_list.setMaximumHeight(QWIDGETSIZE_MAX if strip else self._font_list.sizeHint().height())
