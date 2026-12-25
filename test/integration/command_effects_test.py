"""Sweeps every menu command over a set of starting states, comparing what each does with the effects it declares.

Each command runs in every state that enables it, through the registry with its refusals off. Message boxes are
accepted and other dialogs are cancelled, so a command that opens a dialog isn't required to show its other effects.
"""
import os
import webbrowser
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Optional
from unittest import mock

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWhatsThis, QWidget

from intrapaint.config.cache import Cache
from intrapaint.config.config import Config
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.layers.canvas_ops import resize_canvas
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_resize_mode import LayerResizeMode
from intrapaint.image.text_rect import TextRect
from intrapaint.ui.dock.dock_registry import DockID
from intrapaint.ui.modal.image_filter_modal import ImageFilterModal
from intrapaint.util import command_registry
from intrapaint.util.command import CommandEffect
from intrapaint.util.shared_constants import EDIT_MODE_TXT2IMG
from test.base_test_case import IntraPaintTestCase
from test.image.layers.image_stack_state import select_rect
from test.integration.app_harness import AppHarness
from test.integration.connected_backend import connected_backend, set_loras, LCM_LORA_NAME
from test.modal_entry_points import STATIC_MODAL_FUNCTIONS

IMAGE_SIZE = QSize(120, 100)
ENLARGED_SIZE = QSize(200, 160)
GENERATION_AREA = QRect(10, 20, 80, 70)
SETUP_WINDOW_MODULE = 'intrapaint.ui.window.generator_setup.generator_setup_window'

# The message box buttons that let a command go on, most preferred first. Discard comes before Save.
ACCEPTING_ROLES = (QMessageBox.ButtonRole.DestructiveRole, QMessageBox.ButtonRole.YesRole,
                   QMessageBox.ButtonRole.AcceptRole)

# Generator commands are the only ones that differ between generators, so only these run with Stable Diffusion loaded.
GENERATION_KEYS = (KeyConfig.GENERATE_SHORTCUT, KeyConfig.RESTORE_CHOICES_SHORTCUT, KeyConfig.LORA_SHORTCUT,
                   KeyConfig.PROMPT_STYLE_SHORTCUT, KeyConfig.LCM_MODE_SHORTCUT, KeyConfig.REFRESH_MODELS_SHORTCUT,
                   KeyConfig.CLEAR_MEMORY_SHORTCUT)


class _IdleTaskHolder:
    """Replaces the setup window's `ResultTaskHolder`, so it never searches the network for generators."""

    def run(self, _work: Callable[[], Any], _on_done: Callable[[Any], None]) -> None:
        """Ignores the task."""


class _EffectRecorder:
    """Intercepts dialogs and exits from the application, and records which happened."""

    def __init__(self) -> None:
        self.effects: set[CommandEffect] = set()

    def start(self, test_case: IntraPaintTestCase) -> None:
        """Starts intercepting until the test ends."""
        effects = self.effects

        def _cancel(_dialog: QDialog) -> int:
            effects.add(CommandEffect.OPENS_MODAL)
            return QDialog.DialogCode.Rejected.value

        def _accept(message_box: QMessageBox) -> int:
            effects.add(CommandEffect.MAY_PROMPT)
            for role in ACCEPTING_ROLES:
                for button in message_box.buttons():
                    if message_box.buttonRole(button) == role:
                        button.click()
                        return message_box.result()
            raise AssertionError(f'No button accepts "{message_box.windowTitle()}"')

        def _leave(*_args: Any) -> bool:
            effects.add(CommandEffect.LEAVES_APP)
            return True

        def _static_modal(result: Any) -> Callable[..., Any]:
            def _cancel_static(*_args: Any, **_kwargs: Any) -> Any:
                effects.add(CommandEffect.OPENS_MODAL)
                return result
            return _cancel_static

        test_case.enterContext(mock.patch.object(QDialog, 'exec', _cancel))
        test_case.enterContext(mock.patch.object(QMessageBox, 'exec', _accept))
        for widget_class, functions in STATIC_MODAL_FUNCTIONS:
            for name, result in functions.items():
                test_case.enterContext(mock.patch.object(widget_class, name, staticmethod(_static_modal(result))))
        test_case.enterContext(mock.patch.object(webbrowser, 'open', _leave))
        test_case.enterContext(mock.patch.object(QDesktopServices, 'openUrl', staticmethod(_leave)))
        test_case.enterContext(mock.patch.object(QApplication, 'exit', staticmethod(_leave)))
        test_case.enterContext(mock.patch(f'{SETUP_WINDOW_MODULE}.ResultTaskHolder', _IdleTaskHolder))
        test_case.enterContext(mock.patch.object(command_registry, 'REFUSED_EFFECTS', frozenset()))


@dataclass
class _Observation:
    """Everything a command could change without a dialog, compared before and after it runs."""
    document: Any
    image: Optional[QImage]
    view: Any
    config: dict[tuple[type[Config], str], Any]
    windows: set[QWidget]


class CommandEffectsTest(IntraPaintTestCase):
    """Compares each command's observed effects with its declared ones."""

    def setUp(self) -> None:
        super().setUp()
        self.recorder = _EffectRecorder()
        self.recorder.start(self)
        self.backend = connected_backend()
        self.harness = AppHarness(self, backend=self.backend)
        self.image_path = os.path.join(self.harness.file_dir, 'source.png')
        image = QImage(IMAGE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        assert image.save(self.image_path)
        self.observed: dict[str, set[CommandEffect]] = {}
        self.undeclared: list[str] = []

    def _document(self, active_layer: str) -> None:
        """Opens an image and adds layers, with a selection, context pins, and both undo and redo history.

        `active_layer` names the layer to activate. A text layer is added only to be active, since one makes some
        commands prompt.
        """
        harness = self.harness
        stack = harness.image_stack
        harness.open_image(self.image_path)
        layers = {'source': stack.active_layer}

        def _add_layer(name: str, content_size: QSize, parent: Optional[LayerGroup] = None) -> None:
            # The transparent border lets "Crop to content" change the layer:
            image = QImage(content_size + QSize(8, 8), QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.fillRect(QRect(QPoint(4, 4), content_size), Qt.GlobalColor.green)
            painter.end()
            layers[name] = stack.create_layer(name, image, layer_parent=parent)

        _add_layer('low', QSize(60, 60))
        # New layers go directly above the active layer, so the last one added is the one that can merge down to it:
        stack.active_layer = layers['low']
        layers['group'] = group = stack.create_layer_group('group')
        _add_layer('child', QSize(50, 50), group)
        _add_layer('high', QSize(60, 50))
        _add_layer('middle', QSize(60, 50))
        if active_layer == 'text':
            text_rect = TextRect()
            text_rect.text = 'Text'
            layers['text'] = stack.create_text_layer(text_rect)
        select_rect(stack, QRect(10, 10, 40, 40))
        stack.context_pins.add(QPoint(30, 30))
        stack.generation_area = GENERATION_AREA
        stack.active_layer = layers[active_layer]
        harness.settle()
        stack.context_pins.add(QPoint(50, 40))
        stack.undo_stack.undo()
        harness.settle()

    def _no_image(self) -> None:
        """Opens an image and deletes every layer."""
        stack = self.harness.image_stack
        self.harness.open_image(self.image_path)
        for layer in list(stack.layer_stack.child_layers):
            stack.remove_layer(layer)
        self.harness.settle()

    def _unsaved_image(self) -> None:
        """Makes the plain document's image one that was never saved."""
        self._document('middle')
        self.cache.set(Cache.LAST_FILE_PATH, '')

    def _enlarged_image(self) -> None:
        """Enlarges the canvas and generation area past the file's size, with the opaque source layer active."""
        self._document('source')
        stack = self.harness.image_stack
        resize_canvas(stack, ENLARGED_SIZE, 0, 0, LayerResizeMode.RESIZE_NONE, False)
        stack.generation_area = QRect(QPoint(), ENLARGED_SIZE)
        self.harness.settle()

    def _choosing(self) -> None:
        """Opens the generated image selection view."""
        self._document('middle')
        self.harness.generate()

    def _chosen(self) -> None:
        """Generates, then keeps the original image, so the last options can be reopened."""
        self._choosing()
        self.harness.choose_option(0)

    def _config_entries(self) -> Iterator[tuple[Config, str]]:
        for config in (self.app_config, self.cache):
            for key in config.get_keys():
                yield config, key

    def _view_state(self) -> Any:
        """Returns the image view's placement, and each panel's placement."""
        window = self.harness.window
        viewer = window.image_panel.image_viewer
        docks = [(dock.objectName(), dock.is_removed, dock.isFloating(), window.dockWidgetArea(dock), dock.isHidden())
                 for dock in window.docks]
        return (viewer.scene_scale, viewer.offset.toTuple(), viewer.view_rotation, viewer.view_flipped,
                window.isFullScreen(), docks)

    def _observe(self) -> _Observation:
        harness = self.harness
        return _Observation(harness.state_snapshot(),
                            harness.rendered_image() if harness.image_stack.has_image else None,
                            self._view_state(),
                            {(type(config), key): config.get(key) for config, key in self._config_entries()},
                            {widget for widget in QApplication.topLevelWidgets() if widget.isVisible()})

    def _arrange_view(self) -> None:
        """Zooms, rotates and flips the view, closes the Layers panel and removes the History panel."""
        window = self.harness.window
        if window.isFullScreen():
            window.setWindowState(Qt.WindowState.WindowNoState)
            window.hide()
        if not window.is_image_selector_visible():  # Resetting the panels would close the view.
            window.reset_dock_layout()
            window.dock(DockID.LAYERS).set_open(False)
            window.set_dock_removed(DockID.HISTORY, True)
        viewer = window.image_panel.image_viewer
        viewer.reset_rotation()
        viewer.reset_scale()
        viewer.zoom_in()
        viewer.rotate_view(30)
        viewer.view_flipped = True
        self.harness.settle()

    def _restore(self, before: _Observation, build: Callable[[], None]) -> _Observation:
        """Undoes what a command did, building the state again if undoing its history entries isn't enough. Returns the
        restored state."""
        harness = self.harness
        if QWhatsThis.inWhatsThisMode():
            QWhatsThis.leaveWhatsThisMode()
        for widget in QApplication.topLevelWidgets():
            if widget.isVisible() and widget not in before.windows:
                widget.close()
        stack = harness.image_stack
        undo_stack = stack.undo_stack
        while undo_stack.undo_count() > before.document['undo_count']:
            undo_stack.undo()
        while undo_stack.undo_count() < before.document['undo_count'] and undo_stack.redo_count() > 0:
            undo_stack.redo()
        for config, key in self._config_entries():
            value = before.config[(type(config), key)]
            if config.get(key) != value:
                config.set(key, value)
        layers = {layer.name: layer for layer in stack.all_layers()}
        if before.document['active_layer'] in layers:
            stack.active_layer = layers[before.document['active_layer']]
        harness.settle()
        if self._observe() == before:
            return before
        if self._view_state() != before.view:
            self._arrange_view()
        restored = self._observe()
        if restored != before:
            if harness.window.is_image_selector_visible():
                harness.choose_option(0)
            build()
            self._arrange_view()
            restored = self._observe()
        return restored

    def _sweep(self, state_name: str, build: Callable[[], None], keys: Optional[tuple[str, ...]] = None) -> None:
        """Runs every enabled command, or those in `keys`, from the state `build` creates."""
        harness = self.harness
        build()
        self._arrange_view()
        before = self._observe()
        for command in harness.commands.list_commands():
            if not harness.commands.state(command.key).enabled or (keys is not None and command.key not in keys):
                continue
            self.recorder.effects.clear()
            harness.run_command(command.key)
            effects = set(self.recorder.effects)
            after = self._observe()
            if after.document != before.document or after.image != before.image:
                effects.add(CommandEffect.CHANGES_IMAGE)
            if after.view != before.view:
                effects.add(CommandEffect.CHANGES_VIEW)
            if after.config != before.config:
                effects.add(CommandEffect.CHANGES_CONFIG)
            if len(after.windows - before.windows) > 0:
                effects.add(CommandEffect.OPENS_WINDOW)
            self.observed.setdefault(command.key, set()).update(effects)
            undeclared = effects - command.effects
            if len(undeclared) > 0:
                config_keys = [key for (config, key), value in after.config.items()
                               if value != before.config[(config, key)]]
                self.undeclared.append(f'{command.key} from "{state_name}": '
                                       f'{sorted(effect.name for effect in undeclared)}, config {config_keys}')
            before = self._restore(before, build)

    def test_observed_effects_match_declared(self) -> None:
        """Every command is enabled in some state, has only declared effects, and shows each effect it declares."""
        harness = self.harness
        generators = harness.generators
        self._sweep('no image', self._no_image)
        self._document('middle')
        harness.run_command(KeyConfig.COPY_SHORTCUT)
        with mock.patch.object(ImageFilterModal, 'exec',
                               ImageFilterModal._apply_change):  # pylint: disable=protected-access
            harness.run_command(KeyConfig.INVERT_SHORTCUT)
        self._sweep('image layer', lambda: self._document('middle'))
        self._sweep('text layer', lambda: self._document('text'))
        self._sweep('group', lambda: self._document('group'))
        self._sweep('enlarged image', self._enlarged_image,
                    (KeyConfig.RELOAD_SHORTCUT, KeyConfig.CROP_TO_CONTENT_SHORTCUT))
        self._sweep('never saved', self._unsaved_image, (KeyConfig.SAVE_SHORTCUT, KeyConfig.RELOAD_SHORTCUT))
        self._sweep('choosing an option', self._choosing)
        self._sweep('option chosen', self._chosen, GENERATION_KEYS)

        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        effects = {command.key: command.effects for command in harness.commands.list_commands()}
        for generator in (generators.sd_webui, generators.sd_comfyui):
            set_loras(self.backend, [LCM_LORA_NAME])
            harness.load_generator(generator)
            set_loras(self.backend, [LCM_LORA_NAME, 'new'])
            effects.update({command.key: command.effects for command in harness.commands.list_commands()})
            self._sweep(generator.get_display_name(), lambda: self._document('middle'), GENERATION_KEYS)

        never_enabled = sorted(effects.keys() - self.observed.keys())
        unseen = [f'{key}: {sorted(effect.name for effect in effects[key] - observed)}'
                  for key, observed in self.observed.items()
                  if CommandEffect.OPENS_MODAL not in observed and effects[key] != observed]
        self.assertEqual(self.undeclared, [], 'Commands had effects they do not declare')
        self.assertEqual(unseen, [], 'Commands declare effects they never had')
        self.assertEqual(never_enabled, [], 'No starting state enables these commands')
