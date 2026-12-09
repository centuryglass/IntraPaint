"""
AppController builds the main window and the controllers behind it, and wires them together.

Primary responsibilities:

Initialization:
- Receive the configs from `startup.main`, and pass them to everything it creates.
- Initialize application image data and control structures (via ImageStack).
- Create the main application window, connecting signal handlers and applying cached and command line arguments.
- Create or load the initial image, depending on command line options.
- Build the main application menu structure, and configure when all menu options should be enabled.
- Load application themes, styles, and other display options.
- Create the ToolController, and have the main window build its dock panels (`intrapaint/ui/window/dock_registry.py`).

Image generator management:
- Owns the GeneratorManager (`intrapaint/controller/generator_manager.py`), which builds, selects and switches
  generators.
- Shows or hides image generation tools when the active generator changes, depending on whether it can generate
  images.

Application menu handling:
- Orders the menu bar, and builds one MenuBuilder per menu (`intrapaint/controller/menus/`).
- Refreshes every menu's enabled and visible actions when the image or app state changes.

Image I/O:
- Owns the ImageIO (`intrapaint/controller/image_io.py`) that the File menu (`intrapaint/controller/menus/file_menu.py`)
  and the quit confirmation use.

User settings:
- Owns the SettingsController (`intrapaint/controller/settings_controller.py`), which the GeneratorManager attaches the
  active generator to.
"""
import logging
import platform
import sys
from argparse import Namespace
from typing import Any, Optional

import PySide6
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.a1111_config import A1111Config
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.controller.autosave_controller import AutosaveController
from intrapaint.controller.generation_area_controller import GenerationAreaController
from intrapaint.controller.generator_manager import GeneratorManager
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.controller.image_io import ImageIO, UNTITLED_FILE_NAME
from intrapaint.controller.menu_requirements import met_requirements
from intrapaint.controller.menus.edit_menu import EditMenu, MENU_EDIT
from intrapaint.controller.menus.file_menu import FileMenu, MENU_FILE
from intrapaint.controller.menus.filters_menu import FiltersMenu, MENU_FILTERS
from intrapaint.controller.menus.generation_menu import MENU_GENERATION
from intrapaint.controller.menus.help_menu import HelpMenu, MENU_HELP
from intrapaint.controller.menus.image_menu import ImageMenu, MENU_IMAGE
from intrapaint.controller.menus.layer_menu import LayerMenu, MENU_LAYER
from intrapaint.controller.menus.select_menu import SelectMenu, MENU_SELECT
from intrapaint.controller.menus.tools_menu import ToolsMenu, MENU_TOOLS
from intrapaint.controller.menus.view_menu import ViewMenu, MENU_VIEW
from intrapaint.controller.menus.window_menu import WindowMenu, MENU_WINDOW
from intrapaint.controller.settings_controller import SettingsController
from intrapaint.controller.tool_controller import ToolController
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.tools.base_tool import BaseTool
from intrapaint.tools.generation_area_tool import GenerationAreaTool
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.panel.generators.stable_diffusion_panel import StableDiffusionPanel
from intrapaint.ui.theme import apply_appearance_config
from intrapaint.ui.window.dock_registry import PanelContext
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.ui.window.window_geometry import restore_window
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker, APP_STATE_NO_IMAGE, APP_STATE_EDITING
from intrapaint.util.math_utils import clamp
from intrapaint.util.menu_builder import MenuBuilder
from intrapaint.util.pyinstaller import is_pyinstaller_bundle
from intrapaint.util.qtexcepthook import QtExceptHook
from intrapaint.util.visual.display_size import get_screen_size

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.app_controller'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


APP_NAME = 'IntraPaint'
APP_VERSION = 'v1.5.0'  # x-release-please-version

CONFIRM_QUIT_BUTTON = _tr('Quit without saving')


class AppController(MenuBuilder):
    """AppController coordinates IntraPaint application behavior."""

    def __init__(self, args: Namespace, app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 a1111_config: A1111Config, undo_stack: UndoStack, app_state: AppStateTracker,
                 hotkey_filter: HotkeyFilter) -> None:
        """Builds the editor from the command line arguments `args`, passing the configs and services to everything it
        creates. `undo_stack` becomes the image's history."""
        super().__init__(app_state, key_config)
        app = QApplication.instance() or QApplication(sys.argv)
        app.setApplicationName(APP_NAME)
        app.setApplicationDisplayName(APP_NAME)
        app.setApplicationVersion(APP_VERSION)
        config = app_config
        # Held weakly, since the controller connects to them:
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self._except_hook: Optional[QtExceptHook] = None
        if config.get(AppConfig.USE_ERROR_HANDLER):
            # The hook and the other objects the controller owns hold its callbacks weakly: an owned object that holds
            # the controller makes a cycle, which leaves the whole window to the garbage collector.
            self._except_hook = QtExceptHook(extra_info_cb=held_weakly(self._environment_info))
            self._except_hook.enable()
        cache.apply_args(args)

        # Apply style and theme before creating widgets, which copy the palette and font when they're created:
        apply_appearance_config(config, self)

        # Initialize edited image data structures:
        self._image_stack = ImageStack(config.get(AppConfig.DEFAULT_IMAGE_SIZE), cache.get(Cache.EDIT_SIZE),
                                       config.get(AppConfig.MIN_EDIT_SIZE), config.get(AppConfig.MAX_EDIT_SIZE),
                                       undo_stack, config, cache)
        self._image_stack.has_layers_changed.connect(self._has_layers_changed_slot)
        self._hotkey_filter = hotkey_filter
        self._generation_area_controller = GenerationAreaController(self._image_stack, self._app_state,
                                                                    self._hotkey_filter, cache, config)

        # Initialize main window:
        self._window = MainWindow(self._image_stack, self._app_state, self._hotkey_filter, config, cache, key_config)
        self.menu_window = self._window
        self._settings = SettingsController(self._window, config, cache, key_config,
                                            held_weakly(self._set_alt_window_fractional_bounds))
        self._generators = GeneratorManager(self._window, self._image_stack, self._app_state, args, self._settings,
                                            config, cache, key_config, a1111_config,
                                            held_weakly(self._set_alt_window_fractional_bounds))
        self._image_io = ImageIO(self._window, self._image_stack, self._app_state, config, cache,
                                 held_weakly(self._generators.current_generator))
        autosave = AutosaveController(self._image_stack, self._image_io, self._app_state, config, cache, self._window)
        self._autosave = autosave
        if self._except_hook is not None:
            self._except_hook.set_recovery(autosave.keep_for_recovery, lambda: autosave.enabled)
            self._except_hook.set_parent(self._window)
        self._image_viewer = self._window.image_panel.image_viewer
        self._window.confirm_close = held_weakly(self._confirm_quit)
        if args.window_size is not None:
            width, height = (int(dim) for dim in args.window_size.split('x'))
            self._window.setGeometry(0, 0, width, height)
            self._window.setMaximumSize(width, height)
            self._window.setMinimumSize(width, height)
        else:
            restore_window(self._window, cache.get(Cache.SAVED_MAIN_WINDOW_GEOMETRY))
        # After the geometry, so the docks fit the restored window:
        self._window.restore_dock_state(cache.get(Cache.SAVED_MAIN_WINDOW_STATE), cache.get(Cache.REMOVED_PANELS))
        if args.init_image is not None:
            self._image_io.load(args.init_image)
        if not self._image_stack.has_image:
            image = QImage(config.get(AppConfig.DEFAULT_IMAGE_SIZE), QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(color_controller.new_image_color(cache))
            self._image_stack.load_image(image)

        # Set up menus in the expected order, so menus don't need to be shown in the order they're initialized:
        ordered_menus = [
            MENU_FILE,
            MENU_EDIT,
            MENU_VIEW,
            MENU_IMAGE,
            MENU_LAYER,
            MENU_SELECT,
            MENU_TOOLS,
            MENU_FILTERS,
            MENU_GENERATION,
            MENU_WINDOW,
            MENU_HELP
        ]
        for menu_path in ordered_menus:
            self.add_menu(menu_path)

        # Set up menus:
        self._file_menu = FileMenu(self._app_state, self._window, self._image_stack, self._image_io, config, cache,
                                   key_config)
        self._file_menu.build_menus()
        self._edit_menu = EditMenu(self._app_state, self._window, self._image_stack, self._image_viewer,
                                   self._hotkey_filter, config, cache, key_config, held_weakly(self._settings.show),
                                   held_weakly(self._set_alt_window_centered_bounds))
        self._edit_menu.build_menus()
        self._view_menu = ViewMenu(self._app_state, self._window, self._image_viewer, config, cache, key_config)
        self._view_menu.build_menus()
        self._image_menu = ImageMenu(self._app_state, self._window, self._image_stack, self._image_io, config, cache,
                                     key_config, held_weakly(self._generators.current_generator),
                                     held_weakly(self._set_alt_window_centered_bounds))
        self._image_menu.build_menus()
        self._layer_menu = LayerMenu(self._app_state, self._window, self._image_stack, key_config)
        self._layer_menu.build_menus()
        self._select_menu = SelectMenu(self._app_state, self._window, self._image_stack, cache, key_config)
        self._select_menu.build_menus()
        self._filters_menu = FiltersMenu(self._app_state, self._window, self._image_stack, cache, key_config,
                                         held_weakly(self._set_alt_window_centered_bounds))
        self._filters_menu.build_menus()
        self._help_menu = HelpMenu(self._app_state, self._window, key_config, APP_VERSION)
        self._help_menu.build_menus()
        self._window_menu = WindowMenu(self._app_state, self._window, cache, key_config)
        self._window_menu.build_menus()
        self._generation_menu = self._generators.generation_menu
        self._generation_menu.build_menus()
        self._window.files_dropped.connect(self._file_menu.open_dropped_files)

        self._last_active = self._image_stack.active_layer
        self._active_layer_connections: list[tuple[Any, Any]] = []
        self._connect_active_layer(self._last_active)
        # Signals of objects the controller owns connect to its bound methods, which Qt holds weakly. Qt holds a closure
        # where the garbage collector can't see it, so a closure that captures `self` keeps the controller alive.
        self._image_stack.active_layer_changed.connect(self._active_layer_changed)
        self._image_stack.selection_layer.content_changed.connect(self._refresh_enabled_actions)
        self._image_stack.selected_layers_changed.connect(self._refresh_enabled_actions)
        undo_stack = self._image_stack.undo_stack
        undo_stack.undo_count_changed.connect(lambda _count: self._update_enabled_actions())  # type: ignore
        undo_stack.redo_count_changed.connect(lambda _count: self._update_enabled_actions())  # type: ignore
        undo_stack.clean_changed.connect(lambda _clean: self._update_window_title())  # type: ignore
        cache.connect(self._window, Cache.LAST_FILE_PATH, lambda _path: self._update_window_title())
        self._update_window_title()
        # Re-checks "Reopen last generated options" whenever the stored batch changes, as well as the app state:
        self._window.previous_options_available.connect(self._refresh_enabled_actions)
        self._app_state.signal().connect(lambda _state: self._update_enabled_actions())

        # Set up editing tools and the dock panels:
        self._tool_controller = ToolController(self._image_stack, self._image_viewer, config, cache, key_config)
        self._generation_area_tool = GenerationAreaTool(self._image_stack, self._image_viewer, config, cache,
                                                        key_config)
        self._generation_area_tool.control_panel.edit_resolution_requested.connect(
            self._generators.edit_generation_resolution)
        self._last_active_tool: Optional[BaseTool] = None

        self._tool_controller.active_tool_changed.connect(self._update_cursor_and_control_hint)
        active_tool = self._tool_controller.active_tool
        assert active_tool is not None
        self._update_cursor_and_control_hint(active_tool)
        self._window.set_tool_controller(self._tool_controller)
        self._tools_menu = ToolsMenu(self._app_state, self._window, self._tool_controller, key_config)
        self._tools_menu.build_menus()
        self._generators.generator_changed.connect(self._generator_changed)
        self._generators.load_initial_generator()
        # After the generator loads, so panels start with its tools and `Cache.IMAGE_GENERATION_AVAILABLE`:
        self._window.build_panels(PanelContext(self._image_stack, self._image_viewer, self._tool_controller,
                                               held_weakly(self._settings.show), config, cache, key_config))

        # Restore previous active tool, save future active tool changes
        last_active_tool_key = cache.get(Cache.LAST_ACTIVE_TOOL)
        last_active_tool = self._tool_controller.find_tool_by_key(last_active_tool_key)
        if last_active_tool is not None:
            self._tool_controller.active_tool = last_active_tool

        def _update_last_active_tool(new_active_tool: BaseTool) -> None:
            tool_key = new_active_tool.get_activation_config_key() if isinstance(new_active_tool, BaseTool) else ''
            cache.set(Cache.LAST_ACTIVE_TOOL, tool_key)

        self._tool_controller.active_tool_changed.connect(_update_last_active_tool)

    def _connect_active_layer(self, layer: Layer) -> None:
        """Refreshes menu actions when a property that enables or disables one changes on the active layer."""
        signals = [layer.lock_changed, layer.opacity_changed, layer.composition_mode_changed]
        if isinstance(layer, TransformLayer):
            signals.append(layer.transform_changed)
        self._active_layer_connections = [(sig, sig.connect(self._refresh_enabled_actions)) for sig in signals]

    def _disconnect_active_layer(self) -> None:
        for signal, connection in self._active_layer_connections:
            signal.disconnect(connection)
        self._active_layer_connections = []

    def _active_layer_changed(self, active_layer: Layer) -> None:
        self._disconnect_active_layer()
        self._last_active = active_layer
        self._connect_active_layer(active_layer)
        self._update_enabled_actions()

    def _refresh_enabled_actions(self, *_args) -> None:
        """Calls `_update_enabled_actions`, ignoring the arguments of the signal connected to it."""
        self._update_enabled_actions()

    def _update_image_cursor(self) -> None:
        updated_active_tool = self._tool_controller.active_tool
        if updated_active_tool is not None:
            self._image_viewer.set_cursor(updated_active_tool.cursor)

    def _update_cursor_and_control_hint(self, new_active_tool: BaseTool) -> None:
        self._window.image_panel.set_control_hint(new_active_tool.get_input_hint())
        if self._last_active_tool is not None:
            self._last_active_tool.cursor_change.disconnect(self._update_image_cursor)
        new_active_tool.cursor_change.connect(self._update_image_cursor)
        self._last_active_tool = new_active_tool
        self._update_image_cursor()

    def _environment_info(self) -> str:
        """Returns the environment details appended to error reports."""
        active = self._generators.generator
        generator = active.get_display_name() if active is not None else 'none'
        return '\n'.join((f'IntraPaint version: {APP_VERSION}',
                          f'OS: {platform.platform()}',
                          f'Python: {platform.python_version()}',
                          f'PySide6: {PySide6.__version__}',
                          f'PyInstaller bundle: {is_pyinstaller_bundle()}',
                          f'Active generator: {generator}'))

    def start_app(self) -> None:
        """Start the application."""
        app = QApplication.instance() or QApplication(sys.argv)
        self._window.show()
        self._update_enabled_actions()
        restored = self._autosave.offer_recovery()

        # Discard anything saved to the undo stack during the setup process:
        self._image_stack.undo_stack.clear()
        if restored:  # The recovery copy holds work that was never saved.
            self._image_stack.undo_stack.mark_modified()

        self._app_state.set_app_state(APP_STATE_EDITING if self._image_stack.has_image else APP_STATE_NO_IMAGE)
        app.exec()
        self._autosave.shutdown()
        self._generators.shutdown()
        # Saves scheduled in the last moments before exit never got an event loop to run them:
        for config in (self._app_config(), self._cache(), self._key_config()):
            config.save_pending_changes()

    def _generator_changed(self, generator: ImageGenerator) -> None:
        """Shows image generation tools and controls only while `generator` can generate images."""
        show_image_gen_controls = not isinstance(generator, NullGenerator)
        gen_area_tool = self._tool_controller.find_tool_by_class(GenerationAreaTool)
        if gen_area_tool is not None and not show_image_gen_controls:
            self._tool_controller.remove_tool(gen_area_tool)
        elif gen_area_tool is None and show_image_gen_controls:
            self._tool_controller.add_tool(self._generation_area_tool)
        # Image panels show generation controls, and context pins show and accept edits, while this flag is set. Pins
        # are dropped when it clears:
        self._cache().set(Cache.IMAGE_GENERATION_AVAILABLE, show_image_gen_controls)
        if not show_image_gen_controls:
            self._image_stack.context_pins.clear(False)
        active_tool = self._tool_controller.active_tool
        if active_tool is not None:
            self._window.image_panel.set_control_hint(active_tool.get_input_hint())
        self._generation_area_controller.generation_area_visible = show_image_gen_controls
        # The Stable Diffusion panel owns the resolution, which the generation area panel only summarizes:
        self._generation_area_tool.control_panel.set_resolution_shown(
            isinstance(self._generators.control_panel, StableDiffusionPanel))
        self._update_enabled_actions()

    def _update_enabled_actions(self) -> None:
        met = met_requirements(self._image_stack)
        self._edit_menu.update_required_actions(met, self._app_state.app_state())
        self._layer_menu.update_required_actions(met, self._app_state.app_state())

        for menu in (self._select_menu, self._image_menu, self._layer_menu, self._generation_menu, self._edit_menu):
            menu.refresh_actions()

    def _update_window_title(self) -> None:
        """Shows the open file's name in the window title, marked while it has unsaved changes."""
        file_path = self._cache().get(Cache.LAST_FILE_PATH)
        self._window.setWindowFilePath(file_path if file_path != '' else UNTITLED_FILE_NAME)
        self._window.setWindowModified(not self._image_stack.undo_stack.is_clean())

    def _confirm_quit(self) -> bool:
        """Returns whether closing the main window may proceed, offering to save unsaved changes first."""
        confirmed = self._image_io.confirm_unsaved_changes(CONFIRM_QUIT_BUTTON)
        if confirmed:
            self._image_io.wait_for_pending_save()
        return confirmed

    # Internal/protected:

    def _set_alt_window_fractional_bounds(self, alt_window: QWidget, preferred_scale: float = 0.8) -> None:
        """Set a new window's bounds centered over the main window bounds, scaled to a given fraction of the main
           window dimensions, restricted to ensure it's not smaller than the minimum size hint or larger than the
           screen."""
        window_bounds = self._window.geometry()
        screen_size = get_screen_size(self._window)
        center = window_bounds.center()
        minimum_size = alt_window.minimumSizeHint()
        window_bounds.setWidth(clamp(int(window_bounds.width() * preferred_scale),
                                     min(minimum_size.width(), screen_size.width(), window_bounds.width()),
                                     screen_size.width()))
        window_bounds.setHeight(clamp(int(window_bounds.height() * preferred_scale),
                                      min(minimum_size.height(), screen_size.height(), window_bounds.height()),
                                      screen_size.height()))
        window_bounds.moveCenter(center)
        alt_window.setGeometry(window_bounds)

    def _has_layers_changed_slot(self, has_layers: bool) -> None:
        """Moves the application to the editing state when the image gains a layer, and out of it when it has none."""
        self._app_state.set_app_state(APP_STATE_EDITING if has_layers else APP_STATE_NO_IMAGE)

    def _set_alt_window_centered_bounds(self, alt_window: QWidget) -> None:
        """Set a new window's bounds centered over the main window bounds, scaled to the sizeHint and restricted to
           the screen size, unless the minimum size hint is larger."""
        window_bounds = self._window.geometry()
        center = window_bounds.center()
        size_hint = alt_window.sizeHint()
        minimum_size = alt_window.minimumSizeHint()
        screen_size = get_screen_size(self._window)
        window_bounds.setWidth(max(min(size_hint.width(), screen_size.width()), minimum_size.width()))
        window_bounds.setHeight(max(min(size_hint.height(), screen_size.height()), minimum_size.height()))
        window_bounds.moveCenter(center)
        alt_window.setGeometry(window_bounds)
