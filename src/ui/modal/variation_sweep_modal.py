"""Popup modal that sets up a test variations run for one numeric generation setting.

The popup is the run's confirmation step: nothing generates until its "Generate N images" button is pressed. Enter
never presses it, so a value typed into a field can't start a run. It refuses a run of more than `MAX_SWEEP_IMAGES`
images.
"""
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QKeyEvent
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QDialog, QDoubleSpinBox, QGridLayout, QLabel, \
    QSpinBox, QVBoxLayout, QWidget

from src.config.config import Config
from src.controller.image_generation.variation_sweep import MAX_SWEEP_IMAGES, VariationSweep, resolve_seed, \
    step_decimals, sweep_values
from src.ui.modal.dialog_footer import DialogFooter
from src.util.layout import add_layout
from src.util.shared_constants import APP_ICON_PATH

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
VALUES_PREVIEW = _tr('Values: {values}')
STATUS_TOO_MANY = _tr('That is more than {limit} images. Test fewer values or fewer images per value.')

# The number of values the popup offers by default:
DEFAULT_VALUE_COUNT = 5
# The vertical space between the field rows, in pixels:
ROW_SPACING = 4
# The most values one run can test:
MAX_VALUE_COUNT = MAX_SWEEP_IMAGES


class VariationSweepModal(QDialog):
    """Asks for the values of one numeric config setting to test, and how many images each value gets.

    The range fields default to the setting's full range from `Config.get_range`. `seed` is the cached seed. A seed of
    -1 is resolved once when the popup opens, and the popup names the seed every value uses. `sweep` returns the run
    to start once the dialog is accepted.
    """

    def __init__(self, config: Config, key: str, label: str, seed: int | str,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        minimum, maximum, step = config.get_range(key)
        if minimum is None or maximum is None or step is None:
            raise ValueError(f'Config key {key} needs a numeric range')
        self._key = key
        self._label = label
        self._step = step
        self._decimals = step_decimals(step)
        self._seed = resolve_seed(seed)
        self._min_width = 0
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.setWindowTitle(TITLE_TEXT.format(parameter=label))
        self.setModal(True)

        layout = QVBoxLayout(self)
        seed_label = QLabel(DESCRIPTION_SEED.format(seed=self._seed, parameter=label), self)
        seed_label.setWordWrap(True)
        layout.addWidget(seed_label)

        grid = QGridLayout()
        grid.setVerticalSpacing(ROW_SPACING)
        add_layout(layout, grid)
        self._start_box = self._range_box(minimum, maximum, minimum)
        self._end_box = self._range_box(minimum, maximum, maximum)
        self._count_box = QSpinBox(self)
        self._count_box.setRange(1, MAX_VALUE_COUNT)
        self._count_box.setValue(DEFAULT_VALUE_COUNT)
        self._images_box = QSpinBox(self)
        self._images_box.setRange(1, MAX_SWEEP_IMAGES)
        self._images_box.setValue(1)
        for row, (row_label, box) in enumerate(((LABEL_FROM, self._start_box), (LABEL_TO, self._end_box),
                                                (LABEL_COUNT, self._count_box),
                                                (LABEL_IMAGES_PER_VALUE, self._images_box))):
            grid.addWidget(QLabel(row_label, self), row, 0)
            grid.addWidget(box, row, 1)
            box.valueChanged.connect(self._update_values)
            # A spin box's minimum size hint is smaller than the size its widest value needs, so without this the
            # dialog's minimum size lets the layout clip the numbers.
            box.setMinimumSize(box.sizeHint())

        images_label = QLabel(DESCRIPTION_IMAGES_PER_VALUE.format(seed=self._seed), self)
        images_label.setWordWrap(True)
        layout.addWidget(images_label)
        self._values_label = QLabel(self)
        self._values_label.setWordWrap(True)
        layout.addWidget(self._values_label)
        self._status_label = QLabel(self)
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        self._footer = DialogFooter('', self)
        self._footer.accepted.connect(self._accept_sweep)
        self._footer.rejected.connect(self.reject)
        self._footer.confirm_button.setDefault(False)
        self._footer.confirm_button.setAutoDefault(False)
        if self._footer.cancel_button is not None:
            self._footer.cancel_button.setAutoDefault(False)
        layout.addWidget(self._footer)
        self._update_values()
        self._min_width = self.sizeHint().width()
        self._update_minimum_height()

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

    @property
    def generate_button_enabled(self) -> bool:
        """Whether the "Generate N images" button can start the run."""
        return self._footer.confirm_button.isEnabled()

    @property
    def seed(self) -> int:
        """The seed every value uses."""
        return self._seed

    def set_range(self, start: int | float, end: int | float, count: int, images_per_value: int = 1) -> None:
        """Fills in every field, as if the user had typed the values."""
        for box, value in ((self._start_box, start), (self._end_box, end)):
            if isinstance(box, QSpinBox):
                box.setValue(int(value))
            else:
                box.setValue(float(value))
        self._count_box.setValue(count)
        self._images_box.setValue(images_per_value)

    def range_fields(self) -> list[QAbstractSpinBox]:
        """Returns the fields that set the values and the image count."""
        return [self._start_box, self._end_box, self._count_box, self._images_box]

    def _described_sweep(self) -> VariationSweep:
        """Returns the run the fields describe, whatever its size."""
        values = sweep_values(self._start_box.value(), self._end_box.value(), self._count_box.value(), self._step)
        return VariationSweep(self._key, self._label, values, self._images_box.value(), self._seed, self._decimals)

    def sweep(self) -> Optional[VariationSweep]:
        """Returns the run the fields describe, or None if it would generate more than `MAX_SWEEP_IMAGES` images."""
        sweep = self._described_sweep()
        return sweep if 0 < sweep.image_count <= MAX_SWEEP_IMAGES else None

    def _update_values(self, *_) -> None:
        """Shows the values the fields give and the image count, and enables Generate only within the limit."""
        sweep = self._described_sweep()
        self._values_label.setText(VALUES_PREVIEW.format(values=', '.join(sweep.format_value(value)
                                                                          for value in sweep.values)))
        total = sweep.image_count
        within_limit = self.sweep() is not None
        self._footer.confirm_button.setText(_tr('Generate %n image(s)', None, total))
        self._footer.confirm_button.setEnabled(within_limit)
        self._status_label.setText(_tr('%n image(s) in total.', None, total) if within_limit
                                   else STATUS_TOO_MANY.format(limit=MAX_SWEEP_IMAGES))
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
