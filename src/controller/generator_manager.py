"""Owns the image generators: picks one at startup, switches between them, and owns the generator setup window.

Everything tied to one generator (its settings, menus, dock panels and ControlNet badge) is set up and torn down here.
The rest of the application reacts to `GeneratorManager.generator_changed`.
"""
import logging
from argparse import Namespace
from dataclasses import dataclass
from functools import partial
from typing import Callable, Optional
from weakref import WeakSet

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

from src.config.cache import Cache
from src.controller.image_generation.backend_install.detected_backend import DEFAULT_COMFYUI_URL, DEFAULT_WEBUI_URL
from src.controller.image_generation.glid3_webservice_generator import Glid3WebserviceGenerator, DEFAULT_GLID_URL
from src.controller.image_generation.glid3_xl_generator import Glid3XLGenerator
from src.controller.image_generation.image_generator import ImageGenerator
from src.controller.image_generation.null_generator import NullGenerator
from src.controller.image_generation.sd_adapters.controlnet_adapter import count_enabled_units
from src.controller.image_generation.sd_comfyui_generator import SDComfyUIGenerator
from src.controller.image_generation.sd_generator import STABLE_DIFFUSION_CONFIG_CATEGORY, SDGenerator
from src.controller.image_generation.sd_webui_generator import SDWebUIGenerator
from src.controller.image_generation.test_generator import TestGenerator
from src.controller.menus.generation_menu import GenerationMenu
from src.controller.settings_controller import SettingsController
from src.image.layers.image_stack import ImageStack
from src.ui.layout.panel_fit import held_weakly
from src.ui.modal.modal_utils import show_error_dialog
from src.ui.panel.generators.stable_diffusion_panel import StableDiffusionPanel
from src.ui.window.dock_registry import DockID
from src.ui.window.generator_setup_window import GeneratorSetupWindow
from src.ui.window.main_window import MainWindow
from src.util.application_state import AppStateTracker, APP_STATE_EDITING
from src.util.pyinstaller import is_pyinstaller_bundle
from src.util.rich_text import rich_text_format
from src.util.shared_constants import EDIT_MODE_INPAINT

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.generator_manager'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GENERATION_MODE_SD_WEBUI = 'stable-diffusion-webui'
GENERATION_MODE_COMFYUI = 'comfyui'
GENERATION_MODE_LOCAL_GLID = 'glid-local'
GENERATION_MODE_WEB_GLID = 'glid-api'
GENERATION_MODE_NONE = 'none'
GENERATION_MODE_TEST = 'mock'
GENERATION_MODE_AUTO = 'auto'

CONTROLNET_BADGE_SKIPPED = '!'

GENERATOR_LOAD_ERROR_TITLE = _tr('Loading image generator failed')
GENERATOR_LOAD_ERROR_MESSAGE = _tr('Unable to load the {generator_name} image generator')


@dataclass(frozen=True)
class GeneratorSet:
    """The generators IntraPaint can switch between. `glid_local` is None inside a PyInstaller bundle, which can't
    run it."""
    null: ImageGenerator
    sd_webui: ImageGenerator
    sd_comfyui: ImageGenerator
    glid_web: ImageGenerator
    glid_local: Optional[ImageGenerator]
    test: ImageGenerator


def choose_initial_generator(mode: str, server_url: str, dev: bool, generators: GeneratorSet,
                             bundled: bool) -> ImageGenerator:
    """Returns the generator to load at startup for the `--mode`, `--server_url` and `--dev` arguments.

    An explicit mode picks its generator, except that both GLID-3-XL modes are unsupported when `bundled` is set. Any
    other mode auto-detects, in this order:

    1. a generator whose default URL is `server_url`
    2. the first available of the WebUI, ComfyUI and GLID-3-XL web generators
    3. the test generator, if `dev` is set
    4. local GLID-3-XL, if it is available
    5. the null generator

    Availability checks may contact a server, but nothing is loaded.
    """
    explicit = {GENERATION_MODE_NONE: generators.null,
                GENERATION_MODE_SD_WEBUI: generators.sd_webui,
                GENERATION_MODE_COMFYUI: generators.sd_comfyui,
                GENERATION_MODE_TEST: generators.test}
    if not bundled:
        explicit[GENERATION_MODE_WEB_GLID] = generators.glid_web
        if generators.glid_local is not None:
            explicit[GENERATION_MODE_LOCAL_GLID] = generators.glid_local
    if mode in explicit:
        return explicit[mode]
    if mode != GENERATION_MODE_AUTO:
        logger.error(f'Unexpected mode {mode}, defaulting to mode=auto')
    by_default_url = {DEFAULT_WEBUI_URL: generators.sd_webui,
                      DEFAULT_COMFYUI_URL: generators.sd_comfyui,
                      DEFAULT_GLID_URL: generators.glid_web}
    if server_url in by_default_url:
        return by_default_url[server_url]
    for generator in (generators.sd_webui, generators.sd_comfyui, generators.glid_web):
        if generator.is_available():
            return generator
    if dev:
        return generators.test
    if not bundled and generators.glid_local is not None and generators.glid_local.is_available():
        return generators.glid_local
    logger.info('No valid generator detected, starting with null generator enabled.')
    return generators.null


class GeneratorManager(QObject):
    """Builds the generators and the Generation menu, loads one generator at a time, and shows the setup window.

    Loading a generator attaches it to the settings controller, inserts its menu actions and fills the generation and
    ControlNet docks. `generator_changed` fires once after each successful load.
    """

    generator_changed = Signal(object)

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, args: Namespace,
                 settings: SettingsController, place_window: Callable[[QWidget], None]) -> None:
        """Builds every generator and the Generation menu. The menu is built with `generation_menu.build_menus()`,
        and no generator loads until `load_initial_generator`.

        Parameters
        ----------
        window: MainWindow
            The window whose docks and menu bar show the active generator.
        image_stack: ImageStack
            The image the generators edit.
        app_state: AppStateTracker
            Enables and disables generator actions.
        args: Namespace
            Command line arguments: `mode`, `server_url` and `dev` choose the initial generator, and the generators
            read their own options from it.
        settings: SettingsController
            Shows each loaded generator's settings.
        place_window: Callable[[QWidget], None]
            Sets the setup window's geometry each time it is shown.
        """
        super().__init__()
        self._window = window
        self._app_state = app_state
        self._args = args
        self._settings = settings
        self._place_window = place_window
        self._generator: Optional[ImageGenerator] = None
        self._control_panel: Optional[QWidget] = None
        self._wired_panels: WeakSet[QWidget] = WeakSet()
        self._setup_window: Optional[GeneratorSetupWindow] = None
        self._generators = GeneratorSet(
            null=NullGenerator(window, image_stack, app_state),
            sd_webui=SDWebUIGenerator(window, image_stack, app_state, args),
            sd_comfyui=SDComfyUIGenerator(window, image_stack, app_state, args),
            glid_web=Glid3WebserviceGenerator(window, image_stack, app_state, args),
            glid_local=None if is_pyinstaller_bundle() else Glid3XLGenerator(window, image_stack, app_state, args),
            test=TestGenerator(window, image_stack, app_state))
        self._generation_menu = GenerationMenu(app_state, window, held_weakly(self.start_and_manage_inpainting),
                                               held_weakly(self.show_generator_window),
                                               held_weakly(self.current_generator))
        window.generate_signal.connect(self.start_and_manage_inpainting)

    @property
    def generators(self) -> GeneratorSet:
        """Every generator the manager can load."""
        return self._generators

    @property
    def generation_menu(self) -> GenerationMenu:
        """The Generation menu, which holds the active generator's actions."""
        return self._generation_menu

    @property
    def generator(self) -> Optional[ImageGenerator]:
        """The active generator, or None before the first load."""
        return self._generator

    @property
    def control_panel(self) -> Optional[QWidget]:
        """The active generator's panel in the generation dock, or None if it has none."""
        return self._control_panel

    def current_generator(self) -> Optional[ImageGenerator]:
        """Returns the active generator, or None before the first load. Collaborators hold this as a callback."""
        return self._generator

    def load_initial_generator(self) -> None:
        """Loads the generator `choose_initial_generator` picks from the command line arguments."""
        self.load_image_generator(choose_initial_generator(self._args.mode, self._args.server_url, self._args.dev,
                                                           self._generators, is_pyinstaller_bundle()))

    def load_image_generator(self, generator: ImageGenerator) -> None:
        """Unloads the active generator and loads `generator` in its place.

        If `generator` fails to connect, an error dialog explains, and the previous generator loads again. When there
        was none, or it was `generator` itself, the null generator loads.
        """
        null_generator = self._generators.null
        last_generator = null_generator if self._generator is None else self._generator
        if self._generator is not None:
            self._window.dock(DockID.CONTROLNET).set_content(None)
            self._settings.detach_generator()
            self._generator.clear_menus()
            self._generator.disconnect_or_disable()

        if not generator.configure_or_connect():
            show_error_dialog(self._window, GENERATOR_LOAD_ERROR_TITLE,
                              rich_text_format(GENERATOR_LOAD_ERROR_MESSAGE,
                                               generator_name=generator.get_display_name()))
            assert generator != null_generator
            self.load_image_generator(null_generator if last_generator == generator else last_generator)
            return
        self._generator = generator
        generator.menu_window = self._window
        self._settings.attach_generator(generator)
        generator.build_menus(insert_before=self._generation_menu.generator_anchor)

        self._control_panel = generator.get_control_panel()
        if isinstance(self._control_panel, StableDiffusionPanel):
            # A generator keeps its panel, so each panel's signals connect once:
            if self._control_panel not in self._wired_panels:
                self._wired_panels.add(self._control_panel)
                self._control_panel.setup_requested.connect(self.show_generator_window)
                self._control_panel.settings_requested.connect(
                    held_weakly(partial(self._settings.show, STABLE_DIFFUSION_CONFIG_CATEGORY)))
        self._window.dock(DockID.GENERATION).set_content(self._control_panel)
        self._window.dock(DockID.CONTROLNET).set_content(generator.get_controlnet_panel())
        self._watch_controlnet_badge()
        if self._setup_window is not None:
            self._setup_window.mark_active_generator(generator)
        self.generator_changed.emit(generator)

    def start_and_manage_inpainting(self) -> None:
        """Starts generating with the active generator, or opens the setup window when no generator is in use."""
        if self._app_state.app_state() != APP_STATE_EDITING:
            return
        if self._generator == self._generators.null:
            self.show_generator_window()
        else:
            assert self._generator is not None
            self._generator.start_and_manage_image_generation()

    def show_generator_window(self) -> None:
        """Shows the generator setup window, which lists the test generator only with `--dev` or while it's active."""
        assert self._generator is not None
        generators = self._generators
        if self._setup_window is None:
            self._setup_window = GeneratorSetupWindow()
            self._setup_window.add_generator(generators.sd_webui)
            self._setup_window.add_generator(generators.sd_comfyui)
            if generators.glid_local is not None:
                self._setup_window.add_generator(generators.glid_local)
            self._setup_window.add_generator(generators.glid_web)
            if self._args.dev or self._generator == generators.test:
                self._setup_window.add_generator(generators.test)
            self._setup_window.add_generator(generators.null)
            self._setup_window.activate_signal.connect(self.load_image_generator)
        self._setup_window.mark_active_generator(self._generator)
        self._place_window(self._setup_window)
        self._setup_window.show()
        self._setup_window.raise_()

    def edit_generation_resolution(self) -> None:
        """Opens the Image generation dock in its tab group, and focuses its resolution field."""
        self._window.dock(DockID.GENERATION).set_open(True)
        if isinstance(self._control_panel, StableDiffusionPanel):
            self._control_panel.reveal_resolution()

    def _watch_controlnet_badge(self) -> None:
        """Shows the number of enabled ControlNet units as the ControlNet dock's badge, and keeps it current. Outside
        Inpaint mode, enabled inpainting units make it a caution badge, since requests skip them."""
        dock = self._window.dock(DockID.CONTROLNET)
        generator = self._generator
        keys = generator.get_controlnet_unit_cache_keys() if isinstance(generator, SDGenerator) \
            and generator.get_controlnet_panel() is not None else []
        cache = Cache()

        def _update(*_args) -> None:
            inpainting = cache.get(Cache.EDIT_MODE) == EDIT_MODE_INPAINT
            enabled, skipped = count_enabled_units([cache.get(key) for key in keys], inpainting)
            if enabled == 0:
                dock.set_badge('')
            elif skipped > 0:
                tooltip = _tr('ControlNet: %n of {enabled} enabled unit(s) skipped. Inpainting units only apply in '
                              'Inpaint mode.', 'Tooltip of the ControlNet rail button', skipped)
                dock.set_badge(CONTROLNET_BADGE_SKIPPED, tooltip.format(enabled=enabled), caution=True)
            else:
                dock.set_badge(str(enabled), _tr('ControlNet: %n unit(s) on',
                                                 'Tooltip of the ControlNet rail button', enabled))

        for key in [*keys, Cache.EDIT_MODE]:
            cache.connect(dock, key, _update)
        _update()
