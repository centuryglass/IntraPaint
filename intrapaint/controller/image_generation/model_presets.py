"""Per-model generation presets: the settings a checkpoint works best with, and the changes applying one would make.

A preset names its checkpoint by file stem, so it matches ComfyUI's `name.safetensors` and the WebUI's `name` alike,
in any subfolder. `load_model_presets` builds the install manifest's starter models' presets. `SDGenerator` calls
`offer_model_preset` when the user picks a checkpoint, and `AppConfig.APPLY_MODEL_PRESETS` remembers the user's answer.
"""
import logging
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from PySide6.QtWidgets import QApplication, QWidget
from sd_backend_client.api.shared_data.sampler_names import webui_sampler_name, webui_scheduler_name

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import Config
from intrapaint.config.config_from_key import config_for_key
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest, \
    InstallManifestError, load_install_manifest
from intrapaint.ui.modal.modal_utils import request_confirmation
from intrapaint.util.rich_text import rich_text_format, rich_text_list

logger = logging.getLogger(__name__)

# The QCoreApplication.translate context for strings in this file
TR_ID = 'controller.image_generation.model_presets'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


TITLE_APPLY_MODEL_PRESET = _tr('Apply recommended settings?')
MESSAGE_APPLY_MODEL_PRESET = _tr('{model} works best with different settings. Applying them makes these changes:')
MODEL_PRESET_CHANGE = _tr('{setting} {old_value} → {new_value}')
BUTTON_APPLY_MODEL_PRESET = _tr('Apply')

# Checkpoint file extensions a stem drops. Other dots are part of the name, as in `v1.5-pruned`:
CHECKPOINT_SUFFIXES = ('.safetensors', '.ckpt', '.pt', '.pth', '.bin', '.gguf')


def checkpoint_stem(checkpoint: str) -> str:
    """Returns a checkpoint name without its folders or checkpoint file extension, in lower case."""
    name = checkpoint.replace('\\', '/').rsplit('/', 1)[-1].lower()
    for suffix in CHECKPOINT_SUFFIXES:
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return name


@dataclass(frozen=True)
class ModelPreset:
    """Settings for one checkpoint, by config key.

    `values` holds the value each key should have. `ranges` holds an inclusive `(min, max)` for a numeric key: a
    current value inside it is kept, and one outside moves to the nearest bound. A key holding options takes the
    option matching its value by name, WebUI name or case, and is skipped when the backend offers none.
    """
    name: str
    checkpoint: str
    values: Mapping[str, Any] = field(default_factory=dict)
    ranges: Mapping[str, tuple[float, float]] = field(default_factory=dict)

    def matches(self, checkpoint: str) -> bool:
        """Returns whether a checkpoint name, as a backend lists it, is this preset's."""
        return checkpoint_stem(checkpoint) == checkpoint_stem(self.checkpoint)


@dataclass(frozen=True)
class PresetChange:
    """One setting a preset changes: the config holding it, its key, and its current and new values."""
    config: Config
    key: str
    old_value: Any
    new_value: Any

    def apply(self) -> None:
        """Sets the new value."""
        self.config.set(self.key, self.new_value)

    def describe(self) -> str:
        """Returns the change as a line of plain text: the setting's label, then its old and new values."""
        return MODEL_PRESET_CHANGE.format(setting=self.config.get_label(self.key),
                                          old_value=self._display(self.old_value),
                                          new_value=self._display(self.new_value))

    def _display(self, value: Any) -> str:
        if self.config.get_entry(self.key).options is not None:
            return self.config.get_option_display(self.key, value)
        if isinstance(value, float):
            return f'{value:g}'
        return str(value)


def starter_model_presets(manifest: InstallManifest) -> list[ModelPreset]:
    """Returns a preset for each of the manifest's starter models, from its recommended settings.

    The recommended width and height set the minimum side the default resolution rule upscales small areas to, so the
    resolution still follows the generation area.
    """
    presets = []
    for model in manifest.models:
        settings = model.recommended
        presets.append(ModelPreset(
            name=model.name,
            checkpoint=model.file.file_name,
            values={
                Cache.SAMPLING_METHOD: settings.sampler,
                Cache.SCHEDULER: settings.scheduler,
                Cache.GUIDANCE_SCALE: settings.cfg_scale,
                AppConfig.GENERATION_RESOLUTION_MIN_SIDE: min(settings.width, settings.height),
            },
            ranges={Cache.SAMPLING_STEPS: (settings.min_steps, settings.max_steps)}))
    return presets


def load_model_presets() -> list[ModelPreset]:
    """Returns the bundled install manifest's starter model presets, or none if the manifest fails to load."""
    try:
        return starter_model_presets(load_install_manifest())
    except InstallManifestError as err:
        logger.error(f'Loading starter model presets failed: {err}')
        return []


def find_preset(presets: Iterable[ModelPreset], checkpoint: str) -> Optional[ModelPreset]:
    """Returns the first preset for a checkpoint, or None if it has none."""
    return next((preset for preset in presets if preset.matches(checkpoint)), None)


def _matching_option(options: list[Any], value: Any) -> Optional[Any]:
    """Returns the option equal to `value`, its WebUI name, or either ignoring case, or None if none matches."""
    if value in options:
        return value
    if not isinstance(value, str):
        return None
    names = [value, webui_sampler_name(value), webui_scheduler_name(value)]
    for option in options:
        if isinstance(option, str) and option in names:
            return option
    lower_names = {name.lower() for name in names}
    for option in options:
        if isinstance(option, str) and option.lower() in lower_names:
            return option
    return None


def planned_changes(preset: ModelPreset, *configs: Config) -> list[PresetChange]:
    """Returns the changes applying a preset would make, leaving out values already set and options not offered.

    Each key is read from the first of `configs` that defines it.
    """
    changes = []
    for key, value in preset.values.items():
        config = config_for_key(key, *configs)
        old_value = config.get(key)
        options = config.get_options(key) if config.get_entry(key).options is not None else None
        if options is not None:
            value = _matching_option(options, value)
            if value is None:
                continue
        if value != old_value:
            changes.append(PresetChange(config, key, old_value, value))
    for key, (min_value, max_value) in preset.ranges.items():
        config = config_for_key(key, *configs)
        old_value = config.get(key)
        new_value = type(old_value)(min(max(old_value, min_value), max_value))
        if new_value != old_value:
            changes.append(PresetChange(config, key, old_value, new_value))
    return changes


def offer_model_preset(parent: Optional[QWidget], presets: Iterable[ModelPreset], checkpoint: str, *configs: Config
                       ) -> None:
    """Asks whether to apply a checkpoint's preset, listing each change, and applies it if the user agrees.

    Nothing is asked when the checkpoint has no preset or the preset changes nothing. `AppConfig.APPLY_MODEL_PRESETS`,
    in whichever of `configs` is the `AppConfig`, holds a remembered answer, which skips the question.
    """
    preset = find_preset(presets, checkpoint)
    if preset is None:
        return
    changes = planned_changes(preset, *configs)
    if len(changes) == 0:
        return
    message = (rich_text_format(MESSAGE_APPLY_MODEL_PRESET, model=preset.name)
               + rich_text_list(change.describe() for change in changes))
    app_config = config_for_key(AppConfig.APPLY_MODEL_PRESETS, *configs)
    assert isinstance(app_config, AppConfig)
    if request_confirmation(parent, TITLE_APPLY_MODEL_PRESET, message, AppConfig.APPLY_MODEL_PRESETS, app_config,
                            confirm_label=BUTTON_APPLY_MODEL_PRESET):
        for change in changes:
            change.apply()
