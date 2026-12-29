"""Builds a full `AppController` for integration tests, runs its background work inline and snapshots app state.

`AppHarness` is the only test code that constructs the controller for integration tests or reads its internals, so a
change to how `AppController` is built, or the scripting facade replacing the internals it reads, touches this file
alone (#959).
"""
import tempfile
from typing import Any, Optional
from unittest.mock import patch

from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.app_controller import AppController
from intrapaint.controller.generator_manager import GENERATION_MODE_TEST, GeneratorSet
from intrapaint.controller.image_generation.generation_session import GenerationSession
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.ui.generated_image_selector import GeneratedImageSelector
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.arg_parser import build_arg_parser
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.command_registry import CommandRegistry
from intrapaint.util.visual.image_utils import image_content_bounds
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.fake_sd_backend import FakeSdBackend
from test.qt_settle import settle

DEFAULT_WINDOW_SIZE = QSize(800, 600)


def _rect_data(rect: QRect) -> list[int]:
    return [rect.x(), rect.y(), rect.width(), rect.height()]


def _layer_data(layer: Layer) -> dict[str, Any]:
    """Returns a layer's properties, and its children's, as JSON-ready data."""
    bounds = layer.transformed_bounds if isinstance(layer, TransformLayer) else layer.bounds
    data: dict[str, Any] = {
        'name': layer.name,
        'type': type(layer).__name__,
        'bounds': _rect_data(bounds),
        'visible': layer.visible,
        'opacity': round(layer.opacity, 4),
        'mode': layer.composition_mode.name,
        'locked': layer.locked,
    }
    if isinstance(layer, LayerGroup):
        data['children'] = [_layer_data(child) for child in layer.child_layers]
    return data


class AppHarness:
    """Builds an `AppController` for one test and runs its background tasks on the main thread.

    While the harness is active, `AsyncTask.start` runs each task immediately, so generation and file saves finish
    before the call that starts them returns. Results they post to the main thread wait until `settle`. Autosave is
    off, so no recovery writes run during the test.
    """

    def __init__(self, test_case: IntraPaintTestCase, mode: str = GENERATION_MODE_TEST,
                 backend: Optional[FakeSdBackend] = None, window_size: QSize = DEFAULT_WINDOW_SIZE) -> None:
        """Builds the controller with `--mode mode`, registering cleanups on `test_case`.

        A `backend` is started before the controller is built and stopped after the test. A Stable Diffusion mode
        needs one, with routes for every request the generator sends while connecting.
        """
        if backend is not None:
            backend.start()
            test_case.addCleanup(backend.stop)
        task_patch = patch.object(AsyncTask, 'start', AsyncTask.run)
        task_patch.start()
        test_case.addCleanup(task_patch.stop)
        file_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        test_case.addCleanup(file_dir.cleanup)
        self._file_dir = file_dir.name

        test_case.app_config.set(AppConfig.AUTOSAVE_ENABLED, False)
        args = build_arg_parser(include_edit_params=False).parse_args(
            ['--window_size', f'{window_size.width()}x{window_size.height()}'])
        args.mode = mode
        args.server_url = ''
        args.fast_ngrok_connection = False
        self._controller = AppController(args, test_case.app_config, test_case.cache, test_case.key_config,
                                         test_case.a1111_config, test_case.undo_stack, test_case.app_state,
                                         test_case.hotkey_filter)
        settle()

    @property
    def controller(self) -> AppController:
        """The application controller."""
        return self._controller

    @property
    def commands(self) -> CommandRegistry:
        """Every menu command, by config key."""
        return self._controller.commands

    def run_command(self, key: str) -> None:
        """Runs a menu command by config key, then settles. Raises `CommandRefusedError` if the registry refuses it."""
        self.commands.invoke(key)
        self.settle()

    @property
    def image_stack(self) -> ImageStack:
        """The edited image."""
        return self._controller._image_stack  # pylint: disable=protected-access

    @property
    def window(self) -> MainWindow:
        """The main window, which is never shown."""
        return self._controller._window  # pylint: disable=protected-access

    @property
    def generation_session(self) -> GenerationSession:
        """The session holding generated image options."""
        return self.window.generation_session

    @property
    def file_dir(self) -> str:
        """A temporary directory for the test's files, deleted after the test."""
        return self._file_dir

    @staticmethod
    def settle() -> None:
        """Delivers queued events and zero-interval timers until none are left (`test.qt_settle.settle`)."""
        settle()

    def open_image(self, file_path: str) -> None:
        """Opens an image file for editing, discarding unsaved changes, then settles."""
        self._controller._image_io.load(file_path, confirm_unsaved=False)  # pylint: disable=protected-access
        self.settle()

    def generate(self) -> None:
        """Starts generation with the active generator, then settles, so every result has arrived.

        Raises `CommandRefusedError` if the command is disabled.
        """
        self.run_command(KeyConfig.GENERATE_SHORTCUT)

    def shown_commands(self) -> dict[str, tuple[bool, bool, str, Optional[bool]]]:
        """Returns the enabled, visible, text and checked state each command's `QAction` shows, by config key.

        It doesn't refresh the actions, so a missing refresh trigger shows as a difference from `commands`.
        """
        menus = self._controller._menus  # pylint: disable=protected-access
        shown: dict[str, tuple[bool, bool, str, Optional[bool]]] = {}
        for command_set in menus.command_sets:
            for command in command_set.commands:
                action = menus.get_action(command)
                shown[command.data.config_key] = (action.isEnabled(), action.isVisible(), action.text(),
                                                  action.isChecked() if action.isCheckable() else None)
        return shown

    @property
    def generators(self) -> GeneratorSet:
        """Every generator `load_generator` accepts."""
        return self._controller._generators.generators  # pylint: disable=protected-access

    def load_generator(self, generator: ImageGenerator) -> None:
        """Switches to a generator, then settles. Raises AssertionError if it doesn't load."""
        # pylint: disable-next=protected-access
        if not self._controller._generators.load_image_generator(generator):
            raise AssertionError(f'{generator.get_display_name()} failed to load')
        self.settle()

    @property
    def image_selector(self) -> GeneratedImageSelector:
        """The generated image selection view. Raises AssertionError if it isn't showing."""
        selector = self.window._image_selector  # pylint: disable=protected-access
        if selector is None or not self.window.is_image_selector_visible():
            raise AssertionError('The generated image selection view is not showing')
        return selector

    def choose_option(self, index: int) -> None:
        """Chooses the selection view's option at `index` (zero is the unedited image), as clicking it does, then
        settles."""
        self.image_selector._select_option_and_close(index)  # pylint: disable=protected-access
        self.settle()

    def rendered_image(self) -> QImage:
        """Returns the whole image as it currently renders."""
        self.image_stack.flush_render()
        return self.image_stack.qimage()

    def state_snapshot(self) -> dict[str, Any]:
        """Returns the document's state as JSON-ready data, for `assert_json_matches_snapshot` or comparison.

        It holds the image size, the layer tree, the active and selected layers, the selection's bounds, the generation
        area, the context pins, and the undo and redo counts.
        """
        image_stack = self.image_stack
        image_stack.flush_render()
        selection_layer = image_stack.selection_layer
        selection_bounds = image_content_bounds(selection_layer.mask_image).translated(selection_layer.position)
        undo_stack = image_stack.undo_stack
        return {
            'size': [image_stack.width, image_stack.height],
            'layers': _layer_data(image_stack.layer_stack),
            'active_layer': image_stack.active_layer.name,
            'selected_layers': [layer.name for layer in image_stack.selected_layers_in_order()],
            'selection': None if selection_bounds.isEmpty() else _rect_data(selection_bounds),
            'generation_area': _rect_data(image_stack.generation_area),
            'context_pins': [[pin.x(), pin.y()] for pin in image_stack.context_pins.points],
            'undo_count': undo_stack.undo_count(),
            'redo_count': undo_stack.redo_count(),
        }
