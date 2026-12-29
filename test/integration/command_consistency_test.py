"""Tests that each command's menu entry keeps up with its state through whole workflows.

A `QAction` updates only when something evaluates its command set, and `CommandRegistry` evaluates on every query. A
step after which the two disagree is missing a refresh trigger.
"""
import os
from typing import Any, Callable
from unittest import mock

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.text_rect import TextRect
from intrapaint.ui.modal.image_filter_modal import ImageFilterModal
from intrapaint.util import command_registry
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from test.base_test_case import IntraPaintTestCase
from test.image.layers.image_stack_state import select_rect
from test.integration.app_harness import AppHarness
from test.integration.connected_backend import connected_backend, LCM_LORA_NAME, set_loras

IMAGE_SIZE = QSize(120, 100)


class CommandConsistencyTest(IntraPaintTestCase):
    """Compares every shown `QAction` with the registry after each step of a workflow."""

    def setUp(self) -> None:
        super().setUp()
        self.backend = connected_backend()
        self.harness = AppHarness(self, backend=self.backend)
        self.mismatches: list[str] = []
        self.image_path = os.path.join(self.harness.file_dir, 'source.png')
        image = QImage(IMAGE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        assert image.save(self.image_path)

    def _check(self, step: str) -> None:
        """Records each action that differs from its command's state. The actions are read first, since querying the
        registry refreshes them."""
        self.harness.image_stack.flush_render()
        self.harness.settle()
        shown = self.harness.shown_commands()
        expected = {command.key: (command.enabled, command.visible, command.label, command.checked)
                    for command in self.harness.commands.list_commands()}
        self.assertEqual(shown.keys(), expected.keys(), step)
        self.mismatches += [f'{step}: {key} shows {shown[key]}, but its state is {state}'
                            for key, state in expected.items() if shown[key] != state]

    def _run_steps(self, steps: list[tuple[str, Callable[[], Any]]]) -> None:
        """Runs each named step and checks the actions after it."""
        self._check('start')
        for name, step in steps:
            step()
            self._check(name)

    def _command_steps(self, *keys: str) -> list[tuple[str, Callable[[], Any]]]:
        return [(key, lambda key=key: self.harness.run_command(key)) for key in keys]

    def _assert_consistent(self) -> None:
        self.assertEqual(self.mismatches, [], '\n'.join(['Actions are stale:', *self.mismatches]))

    def test_layer_workflow(self) -> None:
        """Selecting, layer edits, locking, hiding, undo and closing the image all refresh the menus."""
        harness = self.harness
        stack = harness.image_stack

        def _add_text() -> None:
            text_rect = TextRect()
            text_rect.text = 'Text'
            stack.create_text_layer(text_rect)

        def _layer(name: str) -> Any:
            return next(layer for layer in stack.all_layers() if layer.name == name)

        def _activate(name: str) -> None:
            stack.active_layer = _layer(name)

        def _set(name: str, attribute: str, value: Any) -> None:
            setattr(_layer(name), attribute, value)

        def _delete_layers() -> None:
            for layer in list(stack.layer_stack.child_layers):
                stack.remove_layer(layer)

        self._run_steps([
            ('open', lambda: harness.open_image(self.image_path)),
            ('rename source', lambda: setattr(stack.active_layer, 'name', 'source')),
            ('select', lambda: select_rect(stack, QRect(10, 10, 40, 40))),
            ('add layer', lambda: stack.create_layer('top')),
            ('activate top', lambda: _activate('top')),
            ('lock next layer', lambda: _set('source', 'locked', True)),
            ('unlock next layer', lambda: _set('source', 'locked', False)),
            ('hide next layer', lambda: _set('source', 'visible', False)),
            ('show next layer', lambda: _set('source', 'visible', True)),
            ('change opacity', lambda: _set('top', 'opacity', 0.5)),
            ('lock active layer', lambda: _set('top', 'locked', True)),
            ('unlock active layer', lambda: _set('top', 'locked', False)),
            ('hide active layer', lambda: _set('top', 'visible', False)),
            ('show active layer', lambda: _set('top', 'visible', True)),
            ('add text', _add_text),
            ('add group', lambda: stack.create_layer_group('group')),
            ('add child', lambda: stack.create_layer('child', layer_parent=_layer('group'))),
            ('activate child', lambda: _activate('child')),
            ('lock parent', lambda: _set('group', 'locked', True)),
            ('unlock parent', lambda: _set('group', 'locked', False)),
            ('hide parent', lambda: _set('group', 'visible', False)),
            ('show parent', lambda: _set('group', 'visible', True)),
            ('activate group', lambda: _activate('group')),
            ('activate root', lambda: setattr(stack, 'active_layer', stack.layer_stack)),
            ('activate source', lambda: _activate('source')),
            ('add pin', lambda: stack.context_pins.add(QPoint(20, 20))),
            *self._command_steps(
                KeyConfig.CLEAR_CONTEXT_PINS_SHORTCUT, KeyConfig.UNDO_SHORTCUT, KeyConfig.REDO_SHORTCUT,
                KeyConfig.SELECT_ALL_LAYERS_SHORTCUT, KeyConfig.SELECT_PREVIOUS_LAYER_SHORTCUT,
                KeyConfig.SELECT_NEXT_LAYER_SHORTCUT, KeyConfig.EXTEND_LAYER_SELECTION_UP_SHORTCUT,
                KeyConfig.GROUP_LAYERS_SHORTCUT, KeyConfig.UNDO_SHORTCUT, KeyConfig.SELECT_NONE_SHORTCUT,
                KeyConfig.SELECT_ALL_SHORTCUT, KeyConfig.INVERT_SELECTION_SHORTCUT, KeyConfig.UNDO_SHORTCUT,
                KeyConfig.IMAGE_ROTATE_CW_SHORTCUT, KeyConfig.UNDO_SHORTCUT),
            ('activate top', lambda: _activate('top')),
            *self._command_steps(
                KeyConfig.COPY_SHORTCUT, KeyConfig.PASTE_SHORTCUT, KeyConfig.CUT_SHORTCUT,
                KeyConfig.COPY_LAYER_SHORTCUT, KeyConfig.MERGE_LAYER_DOWN_SHORTCUT, KeyConfig.DELETE_LAYER_SHORTCUT),
            ('delete every layer', _delete_layers),
            ('undo deleting', lambda: harness.run_command(KeyConfig.UNDO_SHORTCUT)),
            ('delete the rest again', _delete_layers),
            ('open again', lambda: harness.open_image(self.image_path)),
        ])
        self._assert_consistent()

    def test_view_and_filter_workflow(self) -> None:
        """View toggles, changes made in the settings, and applying a filter refresh the menus."""
        harness = self.harness

        def _apply_filter() -> None:
            # The filter command opens a dialog, which the registry refuses to do:
            with mock.patch.object(command_registry, 'REFUSED_EFFECTS', frozenset()), \
                    mock.patch.object(ImageFilterModal, 'exec',
                                      ImageFilterModal._apply_change):  # pylint: disable=protected-access
                harness.run_command(KeyConfig.INVERT_SHORTCUT)

        toggles = (KeyConfig.TOGGLE_RULERS_SHORTCUT, KeyConfig.TOGGLE_CONTROL_HINTS_SHORTCUT,
                   KeyConfig.TOGGLE_SELECTION_OVERLAY_SHORTCUT, KeyConfig.TOGGLE_CANVAS_EXTRAS_SHORTCUT)
        viewer = harness.window.image_panel.image_viewer
        self._run_steps([
            ('open', lambda: harness.open_image(self.image_path)),
            *self._command_steps(*toggles, *toggles, KeyConfig.FLIP_VIEW_HORIZONTAL_SHORTCUT,
                                 KeyConfig.ROTATE_VIEW_LEFT_SHORTCUT, KeyConfig.RESET_VIEW_ROTATION_SHORTCUT),
            ('change rulers setting', lambda: self.app_config.set(AppConfig.SHOW_RULERS,
                                                                  not self.app_config.get(AppConfig.SHOW_RULERS))),
            ('change extras setting', lambda: self.cache.set(Cache.SHOW_CANVAS_EXTRAS, False)),
            ('flip view', lambda: setattr(viewer, 'view_flipped', True)),
            ('apply filter', _apply_filter),
            *self._command_steps(KeyConfig.REPEAT_FILTER_SHORTCUT, KeyConfig.TOGGLE_FULL_SCREEN_SHORTCUT,
                                 KeyConfig.TOGGLE_FULL_SCREEN_SHORTCUT),
        ])
        harness.window.hide()  # Leaving full screen shows the window.
        self._assert_consistent()

    def test_generation_workflow(self) -> None:
        """Generating, choosing an option, switching generators and refreshing their models refresh the menus."""
        harness = self.harness
        generators = harness.generators
        self._run_steps([
            ('open', lambda: harness.open_image(self.image_path)),
            ('select', lambda: select_rect(harness.image_stack, QRect(10, 10, 40, 40))),
            ('inpaint mode', lambda: self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)),
            ('generate', harness.generate),
            ('choose option', lambda: harness.choose_option(1)),
            *self._command_steps(KeyConfig.RESTORE_CHOICES_SHORTCUT),
            ('choose original', lambda: harness.choose_option(0)),
            ('crop image', lambda: harness.run_command(KeyConfig.CROP_IMAGE_SHORTCUT)),
            ('no generator', lambda: harness.load_generator(generators.null)),
            ('WebUI', lambda: harness.load_generator(generators.sd_webui)),
            ('remove LoRAs', lambda: set_loras(self.backend, [])),
            *self._command_steps(KeyConfig.REFRESH_MODELS_SHORTCUT),
            ('add LoRAs', lambda: set_loras(self.backend, [LCM_LORA_NAME])),
            *self._command_steps(KeyConfig.REFRESH_MODELS_SHORTCUT, KeyConfig.LCM_MODE_SHORTCUT),
            ('ComfyUI', lambda: harness.load_generator(generators.sd_comfyui)),
            ('mock generator', lambda: harness.load_generator(generators.test)),
            ('ComfyUI again', lambda: harness.load_generator(generators.sd_comfyui)),
        ])
        self._assert_consistent()
