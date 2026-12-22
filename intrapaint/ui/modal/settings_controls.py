"""Chooses the control the settings window shows for each config value.

The choice follows the value's type, range, options and `ControlHint`. Every control returned has `value()`,
`setValue()` and a `valueChanged` signal.
"""
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import Config
from intrapaint.config.config_entry import ControlHint
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.input_fields.check_box import CheckBox
from intrapaint.ui.input_fields.line_edit import LineEdit
from intrapaint.ui.input_fields.setting_fields import ColorSettingField, DirectorySettingField, KeybindingField, \
    ModifierSettingField, NumberSettingField, OptionSegmentsField, SizeSettingField, SliderSettingField
from intrapaint.util.parameter import TYPE_BOOL, TYPE_FLOAT, TYPE_INT, TYPE_LIST, TYPE_QSIZE, TYPE_STR
from intrapaint.ui.input_fields.field_factory import create_control_widget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.modal.settings_controls'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ASK_LABEL = _tr('Ask')
ALWAYS_LABEL = _tr('Always')
NEVER_LABEL = _tr('Never')
MINIMAL_MOVE_LABEL = _tr('Minimal move')
CENTER_LABEL = _tr('Center')
OFF_LABEL = _tr('Off')

# Options whose stored values are not meant to be read, or whose labels are short enough for segments. The values are
# the options as stored, and are never translated. A key listed here must have exactly these options.
OPTION_LABELS: dict[str, dict[str, str]] = {
    'always_init_metadata_on_save': {'always_ask': ASK_LABEL, 'confirm': ALWAYS_LABEL, 'cancel': NEVER_LABEL},
    'always_update_metadata_on_save': {'always_ask': ASK_LABEL, 'confirm': ALWAYS_LABEL, 'cancel': NEVER_LABEL},
    'apply_model_presets': {'always_ask': ASK_LABEL, 'confirm': ALWAYS_LABEL, 'cancel': NEVER_LABEL},
    'confirm_panel_removal': {'always_ask': ASK_LABEL, 'confirm': NEVER_LABEL},
    'generation_area_follow_selection': {'minimal_move': MINIMAL_MOVE_LABEL, 'center_on_selection': CENTER_LABEL,
                                         'off': OFF_LABEL},
}

# Numeric settings with a range at most this wide get a slider:
MAX_SLIDER_SPAN = 2000


def is_keybinding(config: Config, key: str) -> bool:
    """Returns whether a config value is a key sequence: a string or list value of a `KeyConfig`.

    The config class decides it, since a category name is translated when the config loads.
    """
    return isinstance(config, KeyConfig) and config.get_data_type(key) in (TYPE_STR, TYPE_LIST)


def _options(config: Config, key: str) -> list:
    """Returns a value's option list, empty if it has none."""
    try:
        return list(config.get_options(key))
    except RuntimeError:
        return []


def create_setting_control(config: Config, key: str, app_config: AppConfig, cache: Cache) -> QWidget:
    """Returns a standalone control for one config value, set to its current value and not connected to the config.

    A color control's dialog reads `app_config` and `cache`. The control carries the key's help ID, except that
    all key binding controls share one, and so do all modifier controls.

    Raises
    ------
    RuntimeError
        If the value's type has no control, such as a list.
    """
    data_type = config.get_data_type(key)
    label = config.get_label(key)
    tooltip = config.get_tooltip(key)
    control: QWidget
    if is_keybinding(config, key) and data_type == TYPE_LIST:
        control = KeybindingField()
    elif data_type == TYPE_BOOL:
        control = CheckBox()
    elif key in OPTION_LABELS and sorted(_options(config, key)) == sorted(OPTION_LABELS[key]):
        control = OptionSegmentsField(OPTION_LABELS[key])
    elif data_type == TYPE_STR and _options(config, key):
        return create_control_widget(config, key, False)
    elif data_type == TYPE_STR:
        hint = config.get_control_hint(key)
        if hint in (ControlHint.COLOR, ControlHint.COLOR_REQUIRED):
            control = ColorSettingField(app_config, cache, allow_theme_default=hint == ControlHint.COLOR)
        elif hint == ControlHint.DIRECTORY:
            control = DirectorySettingField()
        elif is_keybinding(config, key):
            control = ModifierSettingField()
        else:
            control = LineEdit()
    elif data_type in (TYPE_INT, TYPE_FLOAT):
        minimum, maximum, step = config.get_range(key)
        default_step: int | float = 1 if data_type == TYPE_INT else 0.1
        step = step if step is not None else default_step
        if minimum is not None and maximum is not None and maximum - minimum <= MAX_SLIDER_SPAN \
                and minimum < maximum:
            control = SliderSettingField('', config.get(key), minimum, maximum, step=step)
        else:
            control = NumberSettingField('', config.get(key), minimum, maximum, step)
        control.setAccessibleName(label)
    elif data_type == TYPE_QSIZE:
        minimum_size, maximum_size, _ = config.get_range(key)
        control = SizeSettingField(minimum_size if isinstance(minimum_size, QSize) else None,
                                   maximum_size if isinstance(maximum_size, QSize) else None)
    else:
        raise RuntimeError(f'No settings control for {key} of type {data_type}')
    control.setValue(config.get(key))  # type: ignore[attr-defined]
    control.setToolTip(tooltip)
    if isinstance(control, KeybindingField):
        help_id: str = HelpIds.WINDOW_SETTINGS_KEY_BINDING
    elif isinstance(control, ModifierSettingField):
        help_id = HelpIds.WINDOW_SETTINGS_MODIFIER
    else:
        help_id = help_id_for_config_key(key)
    set_help_id(control, help_id, covers_children=True)
    return control
