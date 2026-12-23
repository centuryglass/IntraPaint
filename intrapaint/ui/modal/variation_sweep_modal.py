"""Popup modals that set up a test variations run for one numeric, dropdown or checkbox generation setting.

The popup is the run's confirmation step: nothing generates until its "Generate N images" button is pressed. Enter
never presses it, so a value typed into a field can't start a run. It refuses a run of more than `MAX_SWEEP_IMAGES`
images. The popups take their ranges and options as arguments: `variation_popup` reads them from a `Config` value,
and `parameter_popup` from a ControlNet value's `ParameterDef`.
"""
from typing import Iterable, Optional, Sequence

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QKeyEvent
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QCheckBox, QDialog, QDoubleSpinBox, QGridLayout, \
    QLabel, QScrollArea, QSpinBox, QVBoxLayout, QWidget
from sd_backend_client import ParameterDef

from intrapaint.config.cache import Cache
from intrapaint.config.config import Config
from intrapaint.controller.image_generation.variation_sweep import MAX_SWEEP_IMAGES, ControlNetTarget, SweepTarget, \
    SweepValue, VariationSweep, resolve_seed, step_decimals, sweep_values
from intrapaint.ui.modal.dialog_footer import DialogFooter
from intrapaint.ui.widget.parameter_def_widget import parameter_options, parameter_range
from intrapaint.util.layout import add_layout
from intrapaint.util.parameter import TYPE_STR
from intrapaint.util.shared_constants import APP_ICON_PATH

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.modal.variation_sweep_modal'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


TITLE_TEXT = _tr('Test {parameter} variations')
LABEL_FROM = _tr('From:')
LABEL_TO = _tr('To:')
LABEL_COUNT = _tr('Values:')
LABEL_IMAGES_PER_VALUE = _tr('Images per value:')
DESCRIPTION_SEED = _tr('Every value uses seed {seed}, so only {parameter} changes between them.')
DESCRIPTION_IMAGES_PER_VALUE = _tr('Each value gets the same images: image 1 of every value uses seed {seed}, image 2 '
                                   'uses the next seed, and so on.')
LABEL_OPTIONS = _tr('Options to test:')
VALUES_PREVIEW = _tr('Values: {values}')
DESCRIPTION_MODEL_LOADING = _tr('Each model is loaded separately, so testing several can take a long time.')
STATUS_TOO_MANY = _tr('That is more than {limit} images. Test fewer values or fewer images per value.')
OPTION_ON = _tr('On', 'Test variations option for a checkbox setting')
OPTION_OFF = _tr('Off', 'Test variations option for a checkbox setting')

# The number of values the popup offers by default:
DEFAULT_VALUE_COUNT = 5
# The vertical space between the field rows, in pixels:
ROW_SPACING = 4
# The most values one run can test:
MAX_VALUE_COUNT = MAX_SWEEP_IMAGES
# The most option checkboxes the option popup shows before its list scrolls:
VISIBLE_OPTION_ROWS = 10


class SweepPopup(QDialog):
    """The parts every test variations popup shares: the seed, images per value, total, limit and Generate button.

    `target` is the `Cache` key or ControlNet value to sweep. `seed` is the cached seed. A seed of -1 is resolved once
    when the popup opens, and the popup names the seed every value uses. A subclass adds its value fields between the
    seed text and `images_box`'s row, then calls `_finish_layout`. `sweep` returns the run to start once the dialog is
    accepted.
    """

    def __init__(self, target: SweepTarget, label: str, seed: int | str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._target = target
        self._label = label
        self._seed = resolve_seed(seed)
        self._min_width = 0
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.setWindowTitle(TITLE_TEXT.format(parameter=label))
        self.setModal(True)

        self._layout = QVBoxLayout(self)
        seed_label = QLabel(DESCRIPTION_SEED.format(seed=self._seed, parameter=label), self)
        seed_label.setWordWrap(True)
        self._layout.addWidget(seed_label)
        self.images_box = QSpinBox(self)
        self.images_box.setRange(1, MAX_SWEEP_IMAGES)
        self.images_box.setValue(1)
        self.images_box.valueChanged.connect(self._update_values)
        self._status_label = QLabel(self)
        self._status_label.setWordWrap(True)
        self._footer = DialogFooter('', self)
        self._footer.accepted.connect(self._accept_sweep)
        self._footer.rejected.connect(self.reject)
        self._footer.confirm_button.setDefault(False)
        self._footer.confirm_button.setAutoDefault(False)
        if self._footer.cancel_button is not None:
            self._footer.cancel_button.setAutoDefault(False)

    def _finish_layout(self) -> None:
        """Adds the shared rows below the subclass's fields, and sizes the dialog to fit them."""
        images_label = QLabel(DESCRIPTION_IMAGES_PER_VALUE.format(seed=self._seed), self)
        images_label.setWordWrap(True)
        self._layout.addWidget(images_label)
        self._add_preview_rows(self._layout)
        self._layout.addWidget(self._status_label)
        self._layout.addWidget(self._footer)
        self._update_values()
        self._min_width = self.sizeHint().width()
        self._update_minimum_height()

    def _add_preview_rows(self, layout: QVBoxLayout) -> None:
        """Adds any rows that preview the values, above the status row."""

    def _show_values(self, sweep: VariationSweep) -> None:
        """Updates the preview rows for the run the fields describe."""

    def _described_sweep(self) -> VariationSweep:
        """Returns the run the fields describe, whatever its size."""
        raise NotImplementedError()

    def _make_sweep(self, values: tuple[SweepValue, ...], decimals: int = 0,
                    option_text: tuple[tuple[SweepValue, str], ...] = ()) -> VariationSweep:
        """Returns a run of `values` on the popup's target. `option_text` is kept only for a ControlNet target, whose
        captions can't read option text from a `Config`."""
        target = self._target
        if isinstance(target, ControlNetTarget):
            return VariationSweep(target.cache_key, self._label, values, self.images_box.value(), self._seed, decimals,
                                  target, option_text)
        return VariationSweep(target, self._label, values, self.images_box.value(), self._seed, decimals)

    @property
    def generate_button_enabled(self) -> bool:
        """Whether the "Generate N images" button can start the run."""
        return self._footer.confirm_button.isEnabled()

    @property
    def seed(self) -> int:
        """The seed every value uses."""
        return self._seed

    def sweep(self) -> Optional[VariationSweep]:
        """Returns the run the fields describe, or None if it has no images or more than `MAX_SWEEP_IMAGES`."""
        sweep = self._described_sweep()
        return sweep if 0 < sweep.image_count <= MAX_SWEEP_IMAGES else None

    def _update_values(self, *_) -> None:
        """Shows the image count, and enables Generate only for a run within the limit."""
        sweep = self._described_sweep()
        self._show_values(sweep)
        total = sweep.image_count
        within_limit = self.sweep() is not None
        self._footer.confirm_button.setText(_tr('Generate %n image(s)', None, total))
        self._footer.confirm_button.setEnabled(within_limit)
        if within_limit or total == 0:
            self._status_label.setText(_tr('%n image(s) in total.', None, total))
        else:
            self._status_label.setText(STATUS_TOO_MANY.format(limit=MAX_SWEEP_IMAGES))
        self._update_minimum_height()

    def _update_minimum_height(self) -> None:
        """Sets the minimum size to the preferred width and the height the layout needs at that width.

        The labels wrap, so the layout's own minimum height is too small at narrow widths, and a longer values list
        needs more of it.
        """
        layout = self.layout()
        if layout is not None and self._min_width > 0:
            self.setMinimumSize(self._min_width, layout.totalHeightForWidth(self._min_width))

    def _accept_sweep(self) -> None:
        """Accepts the dialog if the run is within the limit."""
        if self.sweep() is not None:
            self.accept()

    def keyPressEvent(self, event: Optional[QKeyEvent]) -> None:  # pylint: disable=invalid-name
        """Ignores Enter, so only the Generate button starts a run. Other keys work as in any dialog."""
        if event is not None and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)


class VariationSweepModal(SweepPopup):
    """Asks for the values of one numeric setting to test, and how many images each value gets.

    The range fields default to the setting's full range, from `minimum` to `maximum`. `step` is the setting's
    smallest change, and an int `step` makes the values ints.
    """

    def __init__(self, target: SweepTarget, label: str, seed: int | str, minimum: int | float, maximum: int | float,
                 step: int | float, parent: Optional[QWidget] = None) -> None:
        super().__init__(target, label, seed, parent)
        self._step = step
        self._decimals = step_decimals(step)
        self._values_label = QLabel(self)
        self._values_label.setWordWrap(True)

        grid = QGridLayout()
        grid.setVerticalSpacing(ROW_SPACING)
        add_layout(self._layout, grid)
        self._start_box = self._range_box(minimum, maximum, minimum)
        self._end_box = self._range_box(minimum, maximum, maximum)
        self._count_box = QSpinBox(self)
        self._count_box.setRange(1, MAX_VALUE_COUNT)
        self._count_box.setValue(DEFAULT_VALUE_COUNT)
        for row, (row_label, box) in enumerate(((LABEL_FROM, self._start_box), (LABEL_TO, self._end_box),
                                                (LABEL_COUNT, self._count_box),
                                                (LABEL_IMAGES_PER_VALUE, self.images_box))):
            grid.addWidget(QLabel(row_label, self), row, 0)
            grid.addWidget(box, row, 1)
            if box is not self.images_box:
                box.valueChanged.connect(self._update_values)
            # A spin box's minimum size hint is smaller than the size its widest value needs, so without this the
            # dialog's minimum size lets the layout clip the numbers.
            box.setMinimumSize(box.sizeHint())
        self._finish_layout()

    def _range_box(self, minimum: int | float, maximum: int | float, value: int | float) -> QSpinBox | QDoubleSpinBox:
        """Returns a field for one end of the range."""
        box: QSpinBox | QDoubleSpinBox
        if isinstance(self._step, int):
            box = QSpinBox(self)
            box.setRange(int(minimum), int(maximum))
            box.setSingleStep(self._step)
            box.setValue(int(value))
        else:
            box = QDoubleSpinBox(self)
            box.setDecimals(self._decimals)
            box.setRange(float(minimum), float(maximum))
            box.setSingleStep(self._step)
            box.setValue(float(value))
        return box

    def set_range(self, start: int | float, end: int | float, count: int, images_per_value: int = 1) -> None:
        """Fills in every field, as if the user had typed the values."""
        for box, value in ((self._start_box, start), (self._end_box, end)):
            if isinstance(box, QSpinBox):
                box.setValue(int(value))
            else:
                box.setValue(float(value))
        self._count_box.setValue(count)
        self.images_box.setValue(images_per_value)

    def range_fields(self) -> list[QAbstractSpinBox]:
        """Returns the fields that set the values and the image count."""
        return [self._start_box, self._end_box, self._count_box, self.images_box]

    def _add_preview_rows(self, layout: QVBoxLayout) -> None:
        layout.addWidget(self._values_label)

    def _show_values(self, sweep: VariationSweep) -> None:
        self._values_label.setText(VALUES_PREVIEW.format(values=', '.join(sweep.format_value(value)
                                                                          for value in sweep.values)))

    def _described_sweep(self) -> VariationSweep:
        values = sweep_values(self._start_box.value(), self._end_box.value(), self._count_box.value(), self._step)
        return self._make_sweep(values, self._decimals)


class _OptionScrollArea(QScrollArea):
    """A scroll area that prefers its minimum size, so a long option list scrolls instead of growing the dialog."""

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the minimum size, which shows up to `VISIBLE_OPTION_ROWS` options."""
        return self.minimumSize()


class OptionSweepModal(SweepPopup):
    """Asks which options of one dropdown or checkbox setting to test, and how many images each option gets.

    `options` pairs each option with its display text. They are listed as checkboxes in that order, with only
    `current` checked at first. The run tests the checked options in that order. `note` is shown above the options.
    """

    def __init__(self, target: SweepTarget, label: str, seed: int | str,
                 options: Sequence[tuple[SweepValue, str]], current: SweepValue,
                 parent: Optional[QWidget] = None, note: str = '') -> None:
        super().__init__(target, label, seed, parent)
        self._option_text = tuple(options)
        if note != '':
            note_label = QLabel(note, self)
            note_label.setWordWrap(True)
            self._layout.addWidget(note_label)
        self._layout.addWidget(QLabel(LABEL_OPTIONS, self))
        option_list = QWidget()
        option_layout = QVBoxLayout(option_list)
        self._option_boxes: list[tuple[SweepValue, QCheckBox]] = []
        for option, text in self._option_text:
            # A lone & in a model's file name would otherwise mark a mnemonic:
            box = QCheckBox(text.replace('&', '&&'), option_list)
            box.setChecked(option == current and type(option) is type(current))
            box.toggled.connect(self._update_values)
            option_layout.addWidget(box)
            self._option_boxes.append((option, box))
        option_layout.addStretch()
        scroll_area = _OptionScrollArea(self)
        scroll_area.setWidget(option_list)
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        margins = option_layout.contentsMargins()
        rows = min(len(self._option_boxes), VISIBLE_OPTION_ROWS)
        row_height = self._option_boxes[0][1].sizeHint().height() if self._option_boxes else 0
        frame = 2 * scroll_area.frameWidth()
        scroll_area.setMinimumSize(option_list.sizeHint().width() + scroll_area.verticalScrollBar().sizeHint().width()
                                   + frame,
                                   rows * (row_height + option_layout.spacing()) + margins.top() + margins.bottom()
                                   + frame)
        self._layout.addWidget(scroll_area, stretch=1)

        grid = QGridLayout()
        add_layout(self._layout, grid)
        grid.addWidget(QLabel(LABEL_IMAGES_PER_VALUE, self), 0, 0)
        grid.addWidget(self.images_box, 0, 1)
        self.images_box.setMinimumSize(self.images_box.sizeHint())
        self._finish_layout()

    def option_boxes(self) -> list[QCheckBox]:
        """Returns the option checkboxes, in option order."""
        return [box for _option, box in self._option_boxes]

    def set_checked(self, options: Iterable[SweepValue], images_per_value: int = 1) -> None:
        """Checks exactly the given untranslated options and sets the image count, as if the user had."""
        checked = list(options)
        for option, box in self._option_boxes:
            box.setChecked(any(option == value and type(option) is type(value) for value in checked))
        self.images_box.setValue(images_per_value)

    def _described_sweep(self) -> VariationSweep:
        values = tuple(option for option, box in self._option_boxes if box.isChecked())
        return self._make_sweep(values, option_text=self._option_text)


def variation_popup(config: Config, key: str, label: str, seed: int | str,
                    parent: Optional[QWidget] = None) -> SweepPopup:
    """Returns the test variations popup for config value `key`: checkboxes for a dropdown, a range otherwise.

    The model's popup warns that each model takes time to load.

    Raises
    ------
    ValueError
        If a value that isn't a dropdown has no numeric range.
    """
    if config.get_data_type(key) == TYPE_STR:
        options = [(str(option), config.get_option_display(key, str(option))) for option in config.get_options(key)]
        note = DESCRIPTION_MODEL_LOADING if key == Cache.SD_MODEL else ''
        return OptionSweepModal(key, label, seed, options, config.get(key), parent, note)
    minimum, maximum, step = config.get_range(key)
    if minimum is None or maximum is None or step is None:
        raise ValueError(f'Config key {key} needs a numeric range')
    return VariationSweepModal(key, label, seed, minimum, maximum, step, parent)


def parameter_popup(target: ControlNetTarget, parameter: ParameterDef, current: SweepValue, label: str,
                    seed: int | str, parent: Optional[QWidget] = None) -> SweepPopup:
    """Returns the test variations popup for a ControlNet value defined by `parameter`, now set to `current`.

    A checkbox parameter lists On and Off, a dropdown parameter lists its options as its control shows them, and a
    numeric one offers its range and step.

    Raises
    ------
    ValueError
        If the parameter has no options and no finite range (`parameter_range`).
    """
    if isinstance(parameter.default_value, bool):
        return OptionSweepModal(target, label, seed, ((True, OPTION_ON), (False, OPTION_OFF)), current, parent)
    options = parameter_options(parameter)
    if options is not None:
        return OptionSweepModal(target, label, seed, options, current, parent)
    value_range = parameter_range(parameter)
    if value_range is None:
        raise ValueError(f'Parameter {parameter.key} needs options or a finite range')
    return VariationSweepModal(target, label, seed, *value_range, parent=parent)
