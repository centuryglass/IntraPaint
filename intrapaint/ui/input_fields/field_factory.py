"""Builds input widgets for `Parameter` and `Config` values, keeping the model layer free of UI imports.

`intrapaint/util/parameter.py` and `intrapaint/config/` hold typed values, metadata and change signals. Widget
construction and the two-way binding between a widget and a config value live here.
"""
from typing import Any, Callable, Optional, TypeAlias, cast

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

from intrapaint.config.config import Config
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.input_fields.big_int_spinbox import BigIntSpinbox
from intrapaint.ui.input_fields.check_box import CheckBox
from intrapaint.ui.input_fields.combo_box import ComboBox
from intrapaint.ui.input_fields.line_edit import LineEdit
from intrapaint.ui.input_fields.plain_text_edit import PlainTextEdit
from intrapaint.ui.input_fields.pressure_curve_input import PressureCurveInput
from intrapaint.ui.input_fields.segmented_control import DisplayMode, Segment, SegmentedControl
from intrapaint.ui.input_fields.size_field import SizeField
from intrapaint.ui.input_fields.slider_spinbox import IntSliderSpinbox, FloatSliderSpinbox
from intrapaint.util.parameter import (Parameter, ParamType, ParamTypeList, TYPE_BOOL, TYPE_FLOAT, TYPE_INT, TYPE_QSIZE,
                                TYPE_STR)
from intrapaint.util.shared_constants import INT_MIN, INT_MAX, FLOAT_MIN, FLOAT_MAX
from intrapaint.util.signals_blocked import signals_blocked

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.input_fields.field_factory'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


PLACEHOLDER_NO_OPTIONS = _tr('None available')

DynamicFieldWidget: TypeAlias = (BigIntSpinbox | CheckBox | ComboBox | LineEdit | PlainTextEdit | SegmentedControl |
                                 SizeField | IntSliderSpinbox | FloatSliderSpinbox | PressureCurveInput)


def create_input_widget(param: Parameter,
                        multi_line=False,
                        allow_segmented_control=True,
                        option_display: Optional[Callable[[ParamType], str]] = None) -> DynamicFieldWidget:
    """Creates a widget that can be used to set a parameter.

    `option_display` maps an option to the text shown for it. The widget's value is always the option itself. A
    parameter with exactly two options gets a `SegmentedControl` unless `allow_segmented_control` is false. Any other
    option list gets a `ComboBox`, including an empty one: a parameter with an option list never gets a text field.
    An empty `ComboBox` is disabled and shows `PLACEHOLDER_NO_OPTIONS`.
    """
    display = option_display if option_display is not None else str
    if multi_line and param.type_name != TYPE_STR:
        raise ValueError(f'multi_line=True is only valid for text parameters, value {param.name}'
                         f' is {param.type_name}')
    if param.options is not None:
        if multi_line:
            raise ValueError('multi_line=True is not valid for parameters with fixed option lists')
        assert param.type_name == TYPE_STR, 'Widget support for non-string option lists is not implemented'
        if len(param.options) == 2 and allow_segmented_control:
            segmented = SegmentedControl([Segment(str(option), display(option)) for option in param.options],
                                         DisplayMode.LABEL, combo_fallback=True)
            assert param.default_value is None or isinstance(param.default_value, str)
            if param.default_value is not None:
                segmented.setValue(param.default_value)
            input_field = cast(DynamicFieldWidget, segmented)
        else:
            combo_box = ComboBox()
            combo_box.setPlaceholderText(PLACEHOLDER_NO_OPTIONS)
            for option in param.options:
                combo_box.addItem(display(option), userData=option)
            combo_box.setEnabled(combo_box.count() > 0)
            if param.default_value is not None and combo_box.count() > 0:
                index = combo_box.findData(param.default_value)
                assert index >= 0
                combo_box.setCurrentIndex(index)
            input_field = cast(DynamicFieldWidget, combo_box)
    elif param.type_name == TYPE_INT:
        if (param.maximum is not None and param.maximum > INT_MAX) or (param.minimum is not None
                                                                       and param.minimum < INT_MIN):
            spin_box = BigIntSpinbox()
        else:
            spin_box = IntSliderSpinbox()
        spin_box.setMinimum(cast(int, param.minimum) if param.minimum is not None else INT_MIN)
        spin_box.setMaximum(cast(int, param.maximum) if param.maximum is not None else INT_MAX)
        if param.single_step is not None:
            spin_box.setSingleStep(int(param.single_step))
        assert param.default_value is None or isinstance(param.default_value, int)
        spin_box.setValue(param.default_value if param.default_value is not None else max(0, spin_box.minimum()))
        if isinstance(spin_box, IntSliderSpinbox) and (param.minimum is None or param.maximum is None):
            spin_box.set_slider_included(False)
        input_field = cast(DynamicFieldWidget, spin_box)
    elif param.type_name == TYPE_FLOAT:
        spin_box = FloatSliderSpinbox()
        spin_box.setMinimum(cast(float, param.minimum) if param.minimum is not None else FLOAT_MIN)
        spin_box.setMaximum(cast(float, param.maximum) if param.maximum is not None else FLOAT_MAX)
        if param.single_step is not None:
            spin_box.setSingleStep(float(param.single_step))
        assert param.default_value is None or isinstance(param.default_value, float)
        spin_box.setValue(param.default_value if param.default_value is not None else max(0.0, spin_box.minimum()))
        if param.minimum is None or param.maximum is None:
            spin_box.set_slider_included(False)
        input_field = cast(DynamicFieldWidget, spin_box)
    elif param.type_name == TYPE_STR:
        text_box: PlainTextEdit | LineEdit = PlainTextEdit() if multi_line else LineEdit()
        if param.default_value is not None:
            assert isinstance(param.default_value, str)
            text_box.setValue(param.default_value)
        input_field = cast(DynamicFieldWidget, text_box)
    elif param.type_name == TYPE_BOOL:
        check_box = CheckBox()
        if param.default_value is not None:
            check_box.setChecked(bool(param.default_value))
        input_field = cast(DynamicFieldWidget, check_box)
    elif param.type_name == TYPE_QSIZE:
        size_field = SizeField()
        if param.minimum is not None:
            assert isinstance(param.minimum, QSize)
            size_field.minimum = param.minimum
        if param.maximum is not None:
            assert isinstance(param.maximum, QSize)
            size_field.maximum = param.maximum
        if param.single_step is not None:
            size_field.set_single_step(int(param.single_step))
        if param.default_value is not None:
            assert isinstance(param.default_value, QSize)
            size_field.setValue(param.default_value)
        input_field = cast(DynamicFieldWidget, size_field)
    else:
        raise RuntimeError(f'create_input_widget not supported for type {param.type_name}')
    if len(param.description) > 0:
        input_field.setToolTip(param.description)
    return input_field


def create_control_widget(config: Config, key: str, connect_to_config: bool = True,
                          multi_line=False) -> DynamicFieldWidget:
    """Returns a widget that adjusts a config value, tagged with the key's help ID. Unless connect_to_config is false,
    changes propagate to the config, and later config changes (including option list changes) propagate back to the
    widget."""
    entry = config.get_entry(key)
    control_widget = create_input_widget(entry, multi_line, False,
                                         lambda option: config.get_option_display(key, option))
    set_help_id(control_widget, help_id_for_config_key(key), covers_children=True)
    if not isinstance(control_widget, ComboBox) or control_widget.findData(entry.get_value()) >= 0:
        control_widget.setValue(entry.get_value())
    if isinstance(control_widget, CheckBox):
        control_widget.setText(entry.name)
    if not connect_to_config:
        return control_widget

    def _update_config(new_value: Any) -> None:
        config.set(key, new_value)

    assert hasattr(control_widget, 'valueChanged')
    control_widget.valueChanged.connect(_update_config)

    def _update_control(new_value: Any) -> None:
        if control_widget.value() != new_value:
            if isinstance(control_widget, ComboBox):
                current_options = config.get_options(key)
                widget_options = [control_widget.itemData(i) for i in range(control_widget.count())]
                if widget_options != current_options:
                    with signals_blocked(control_widget):
                        while control_widget.count() > 0:
                            control_widget.removeItem(0)
                        for new_option in current_options:
                            control_widget.addItem(config.get_option_display(key, new_option), userData=new_option)
                    control_widget.setEnabled(control_widget.count() > 0)
                if control_widget.findData(new_value) < 0:
                    return
            control_widget.setValue(new_value)

    config.connect(control_widget, key, _update_control)

    if isinstance(control_widget, ComboBox):
        combobox = control_widget

        def _update_options(new_options: ParamTypeList) -> None:
            # Reselect the config's value, not the combo box's: the box is empty after the options are cleared, but
            # the config keeps its value. A value missing from the new options shows the first one, which
            # `Config.update_options` then assigns.
            last_selected = config.get(key)
            with signals_blocked(combobox):
                while combobox.count() > 0:
                    combobox.removeItem(0)
                for option in new_options:
                    combobox.addItem(config.get_option_display(key, option), userData=option)
                new_index = combobox.findData(last_selected)
                if new_index >= 0:
                    combobox.setCurrentIndex(new_index)
            combobox.setEnabled(combobox.count() > 0)

        config.connect_to_option_changes(combobox, key, _update_options)
    return control_widget
