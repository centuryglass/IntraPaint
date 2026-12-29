"""Owns the image generators: picks one at startup, switches between them, and owns the generator setup window.

Everything tied to one generator (its settings, menus, dock panels and ControlNet badge) is set up and torn down here.
The rest of the application reacts to `GeneratorManager.generator_changed`.

It also starts a saved ComfyUI backend's install when nothing answers at its URL, through a `BackendLauncher`. The
current generator stays loaded while the install starts, and the ComfyUI generator loads once it serves. The setup
window's Start runs an install without loading its generator. Loading any other generator stops every process the
launcher started.

The setup window's "Install ComfyUI" runs through a `BackendInstaller`, which keeps running while the window is
closed. Quitting cancels it, and the saved entry keeps its pending install, so a later session can resume it. Starter
model downloads from the window's Models section run the same way, through a `ModelDownloader`; a cancelled download
keeps its partial file, so downloading the model again resumes it. A finished download into the connected backend
refreshes its generator's model lists.

When auto-detection at startup finds nothing to load, launch or start later, `offer_setup_at_startup` opens the setup
window on its add page with the page's startup footer, once per launch. The footer's "Don't show at startup" writes
`Cache.SKIP_GENERATOR_SETUP_AT_STARTUP`.
"""
import logging
from argparse import Namespace
from dataclasses import dataclass
from functools import partial
from typing import Callable, Optional, Sequence
from weakref import WeakSet

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.a1111_config import A1111Config
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.backend_detection import entry_install_path
from intrapaint.controller.image_generation.backend_install.backend_installer import BackendInstaller, \
    InstallOutcome
from intrapaint.controller.image_generation.backend_install.backend_launcher import BackendLauncher
from intrapaint.controller.image_generation.backend_install.comfy_cli_engine import ComfyCliEngine
from intrapaint.controller.image_generation.backend_install.install_engine import InstallEngine, InstallPlan, \
    InstallProgress, InstallStepId
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest, \
    InstallManifestError, StarterModel, load_install_manifest
from intrapaint.controller.image_generation.backend_install.managed_comfyui import WaitResult
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadResult, ModelDownloader
from intrapaint.controller.image_generation.backend_status import BackendState, probe_backend
from intrapaint.controller.image_generation.glid3_webservice_generator import Glid3WebserviceGenerator
from intrapaint.controller.image_generation.glid3_xl_generator import Glid3XLGenerator
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_WEBUI, \
    SavedBackend, load_backends, target_for_active_id
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import count_enabled_units
from intrapaint.controller.image_generation.sd_comfyui_generator import SDComfyUIGenerator
from intrapaint.controller.image_generation.sd_generator import STABLE_DIFFUSION_CONFIG_CATEGORY, SDGenerator
from intrapaint.controller.image_generation.sd_webui_generator import SDWebUIGenerator
from intrapaint.controller.image_generation.test_generator import TestGenerator
from intrapaint.controller.menus.generation_menu import GenerationMenu
from intrapaint.controller.settings_controller import SettingsController
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.ui.panel.generators.stable_diffusion_panel import StableDiffusionPanel
from intrapaint.ui.dock.dock_registry import DockID
from intrapaint.ui.window.generator_setup.backend_rows import row_key_for_target
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from intrapaint.ui.window.raise_window import raise_window
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.command_registry import CommandRegistry
from intrapaint.util.menu_builder import MenuBuilder
from intrapaint.util.pyinstaller import is_pyinstaller_bundle
from intrapaint.util.result_task import TaskRunner
from intrapaint.util.rich_text import escape_rich_text, rich_text_format
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT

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


# Milliseconds between showing that a connection starts and connecting, which blocks the GUI thread. Long enough for the
# setup window to paint the status, since Qt schedules a paint a few milliseconds after the change:
CONNECT_DELAY_MS = 50


@dataclass(frozen=True)
class _PendingConnection:
    """A connection the setup window shows as "Connecting..." and `GeneratorManager` is about to make."""
    target: BackendTarget
    login: Optional[tuple[str, str]] = None
    """The username and password the setup window checked, for a WebUI that needs them."""
    check_first: bool = False
    """Whether to launch the target's install, or ask for its login, if it needs that before connecting."""


@dataclass(frozen=True)
class GeneratorSet:
    """The generators IntraPaint can switch between. `glid_local` is None inside a PyInstaller bundle, which can't
    run it."""
    null: ImageGenerator
    sd_webui: SDGenerator
    sd_comfyui: SDGenerator
    glid_web: ImageGenerator
    glid_local: Optional[ImageGenerator]
    test: ImageGenerator


def target_for_kind(kind: str, server_url: str, backends: list[SavedBackend], active_id: str) -> BackendTarget:
    """Returns the server an explicit choice of a Stable Diffusion kind connects to.

    That is the `--server_url` URL if set, else the active backend if it has that kind, else the first saved entry of
    that kind, else the kind's local default server.
    """
    if server_url:
        return BackendTarget.for_url(kind, server_url, backends)
    active = target_for_active_id(active_id, backends)
    if active is not None and active.kind == kind:
        return active
    entry = next((backend for backend in backends if backend.kind == kind), None)
    return BackendTarget.local_default(kind) if entry is None else BackendTarget.for_entry(entry)


def _auto_detect_targets(server_url: str, backends: list[SavedBackend], active_id: str) -> list[BackendTarget]:
    """Returns the Stable Diffusion servers auto-detection tries, in order, without repeats."""
    if server_url:
        return [BackendTarget.for_url(kind, server_url, backends)
                for kind in (KIND_WEBUI, KIND_COMFYUI)]
    active = target_for_active_id(active_id, backends)
    candidates = ([] if active is None else [active]) + [BackendTarget.for_entry(entry) for entry in backends] \
        + [BackendTarget.local_default(KIND_WEBUI), BackendTarget.local_default(KIND_COMFYUI)]
    targets: list[BackendTarget] = []
    for candidate in candidates:
        if all(target.active_id != candidate.active_id for target in targets):
            targets.append(candidate)
    return targets


def choose_initial_generator(mode: str, dev: bool, generators: GeneratorSet, bundled: bool, server_url: str = '',
                             backends: Optional[list[SavedBackend]] = None, active_id: str = '') -> ImageGenerator:
    """Returns the generator to load at startup for the `--mode`, `--dev` and `--server_url` arguments, and sets the
    server a chosen Stable Diffusion generator connects to.

    An explicit mode picks its generator, except that both GLID-3-XL modes are unsupported when `bundled` is set. The
    Stable Diffusion modes connect to the server `target_for_kind` picks. Any other mode auto-detects, in this order:

    1. with `server_url`, that URL as WebUI, then as ComfyUI. Without it, the backend `active_id` names
       (`Cache.ACTIVE_BACKEND`), then each of `backends` in order, then the WebUI and ComfyUI local default servers.
    2. the GLID-3-XL web generator
    3. the test generator, if `dev` is set
    4. local GLID-3-XL, if it is available
    5. the null generator

    Availability checks may contact a server, but nothing is loaded.
    """
    backends = [] if backends is None else backends
    sd_generators = {KIND_WEBUI: generators.sd_webui, KIND_COMFYUI: generators.sd_comfyui}
    sd_modes = {GENERATION_MODE_SD_WEBUI: KIND_WEBUI, GENERATION_MODE_COMFYUI: KIND_COMFYUI}
    if mode in sd_modes:
        kind = sd_modes[mode]
        generator = sd_generators[kind]
        generator.set_backend_target(target_for_kind(kind, server_url, backends, active_id))
        return generator
    explicit = {GENERATION_MODE_NONE: generators.null,
                GENERATION_MODE_TEST: generators.test}
    if not bundled:
        explicit[GENERATION_MODE_WEB_GLID] = generators.glid_web
        if generators.glid_local is not None:
            explicit[GENERATION_MODE_LOCAL_GLID] = generators.glid_local
    if mode in explicit:
        return explicit[mode]
    if mode != GENERATION_MODE_AUTO:
        logger.error(f'Unexpected mode {mode}, defaulting to mode=auto')
    for target in _auto_detect_targets(server_url, backends, active_id):
        generator = sd_generators[target.kind]
        generator.set_backend_target(target)
        if generator.is_available():
            return generator
    if generators.glid_web.is_available():
        return generators.glid_web
    if dev:
        return generators.test
    if not bundled and generators.glid_local is not None and generators.glid_local.is_available():
        return generators.glid_local
    logger.info('No valid generator detected, starting with null generator enabled.')
    return generators.null


def load_bundled_manifest() -> Optional[InstallManifest]:
    """Returns the bundled install manifest. One that won't load is logged, and returns None."""
    try:
        return load_install_manifest()
    except InstallManifestError as err:
        logger.error(f'Backend installs and starter model downloads are unavailable: {err}')
        return None


def _answers(target: BackendTarget) -> bool:
    """Returns whether a server answers as its kind, with or without a login. Blocks for a network check."""
    return probe_backend(target.kind, target.url).state != BackendState.UNREACHABLE


class GeneratorManager(QObject):
    """Builds the generators and the Generation menu, loads one generator at a time, and shows the setup window.

    Loading a generator attaches it to the settings controller, inserts its menu actions and fills the generation and
    ControlNet docks. `generator_changed` fires once after each successful load.
    """

    generator_changed = Signal(object)

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, args: Namespace,
                 settings: SettingsController, menus: MenuBuilder, commands: CommandRegistry,
                 app_config: AppConfig, cache: Cache, key_config: KeyConfig, a1111_config: A1111Config,
                 place_window: Callable[[QWidget], None],
                 window_task_runner: Optional[TaskRunner] = None, launcher: Optional[BackendLauncher] = None,
                 installer: Optional[BackendInstaller] = None,
                 install_engines: Optional[Sequence[InstallEngine]] = None,
                 downloader: Optional[ModelDownloader] = None) -> None:
        """Builds every generator and the Generation menu. The caller adds `generation_menu` to `menus` and
        `commands`, and no generator loads until `load_initial_generator`.

        Parameters
        ----------
        window: MainWindow
            The window whose docks show the active generator.
        image_stack: ImageStack
            The image the generators edit.
        app_state: AppStateTracker
            Decides which generator actions are enabled.
        args: Namespace
            Command line arguments: `mode` and `dev` choose the initial generator, and the generators
            read their own options from it.
        settings: SettingsController
            Shows each loaded generator's settings.
        menus: MenuBuilder
            Shows the active generator's commands.
        commands: CommandRegistry
            Holds the active generator's commands while it is loaded.
        app_config: AppConfig
            Passed to the generators.
        cache: Cache
            Holds the saved backends and the active one, and the ControlNet units the dock badge counts. Passed to the
            generators.
        key_config: KeyConfig
            Defines the Generation menu's labels and shortcuts. Passed to the generators.
        a1111_config: A1111Config
            Passed to the WebUI generator.
        place_window: Callable[[QWidget], None]
            Sets the setup window's geometry each time it is shown.
        window_task_runner: TaskRunner, optional
            Runs the setup window's network checks. Tests pass one that runs them in place.
        launcher: BackendLauncher, optional
            Starts and stops saved backends' installs. Tests pass one with a fake process runner.
        installer: BackendInstaller, optional
            Runs the installs the setup window asks for.
        install_engines: Sequence[InstallEngine], optional
            The engines the setup window may install with. Defaults to comfy-cli, from the bundled install
            manifest, or none if that won't load. Tests pass a fake.
        downloader: ModelDownloader, optional
            Runs the starter model downloads the setup window asks for. Tests pass one with a fake download.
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
        # The `_watch_controlnet_badge` update connected to the ControlNet dock's `removed_changed`, replaced with each
        # generator:
        self._controlnet_removed_update: Optional[Callable[..., None]] = None
        self._setup_window: Optional[GeneratorSetupWindow] = None
        self._window_task_runner = window_task_runner
        self._cache = cache
        self._launcher = BackendLauncher(self) if launcher is None else launcher
        self._launcher.launch_started.connect(self._launch_started)
        self._launcher.launch_finished.connect(self._launch_finished)
        self._launcher.log_line.connect(self._launch_output)
        self._launcher.running_changed.connect(self._running_changed)
        self._app_config = app_config
        self._manifest = load_bundled_manifest()
        self._install_engines: list[InstallEngine] = []
        if install_engines is not None:
            self._install_engines = list(install_engines)
        elif self._manifest is not None:
            self._install_engines = [ComfyCliEngine(self._manifest)]
        self._installer = BackendInstaller(self) if installer is None else installer
        self._installer.install_started.connect(self._install_started)
        self._installer.install_progress.connect(self._install_progress)
        self._installer.install_finished.connect(self._install_finished)
        self._downloader = ModelDownloader(self) if downloader is None else downloader
        self._downloader.download_started.connect(self._download_progress)
        self._downloader.download_progress.connect(self._download_progress)
        self._downloader.download_finished.connect(self._download_finished)
        # Entries whose generator loads once their launch is ready. A launch from the setup window's Start isn't here:
        self._connect_on_ready: set[str] = set()
        # The connection `_connect_timer` makes when it fires:
        self._pending_connection: Optional[_PendingConnection] = None
        self._connect_timer = QTimer(self)
        self._connect_timer.setSingleShot(True)
        self._connect_timer.setInterval(CONNECT_DELAY_MS)
        self._connect_timer.timeout.connect(self.run_pending_connection)
        # Why each row's last connection failed, by row key, for a setup window opened after it. Only failures an error
        # dialog reported are here, since the window that asked for any other already shows it:
        self._connect_failures: dict[str, str] = {}
        # Whether `offer_setup_at_startup` opens the setup window, set by `load_initial_generator`:
        self._offer_setup = False
        # Each entry's last launch failure message and output tail, for a setup window opened after it:
        self._launch_failures: dict[str, tuple[str, list[str]]] = {}
        self._generators = GeneratorSet(
            null=NullGenerator(window, image_stack, app_state, cache, app_config, key_config),
            sd_webui=SDWebUIGenerator(window, image_stack, app_state, cache, app_config, key_config, a1111_config,
                                      args),
            sd_comfyui=SDComfyUIGenerator(window, image_stack, app_state, cache, app_config, key_config, args),
            glid_web=Glid3WebserviceGenerator(window, image_stack, app_state, cache, app_config, key_config, args),
            glid_local=None if is_pyinstaller_bundle() else Glid3XLGenerator(window, image_stack, app_state, cache,
                                                                             app_config, key_config, args),
            test=TestGenerator(window, image_stack, app_state, cache, app_config, key_config))
        self._menus = menus
        self._commands = commands
        self._generation_menu = GenerationMenu(app_state, window, key_config,
                                               held_weakly(self.start_and_manage_inpainting),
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

    @property
    def launcher(self) -> BackendLauncher:
        """Starts and stops saved backends' installs."""
        return self._launcher

    @property
    def installer(self) -> BackendInstaller:
        """Runs the installs the setup window asks for."""
        return self._installer

    @property
    def downloader(self) -> ModelDownloader:
        """Returns the downloader that runs the setup window's starter model downloads."""
        return self._downloader

    def load_initial_generator(self) -> None:
        """Loads the generator `choose_initial_generator` picks from the command line arguments.

        Without `--server_url`, a saved ComfyUI backend whose install has "Start with IntraPaint" on is launched
        when auto-detection found nothing, or when `--mode comfyui` names it and it doesn't answer. The null
        generator loads while it starts.

        Also decides whether `offer_setup_at_startup` opens the setup window: only in auto mode without
        `--server_url`, when the null generator loads, no saved entry is launchable, and
        `Cache.SKIP_GENERATOR_SETUP_AT_STARTUP` is off.

        First stops any ComfyUI a previous IntraPaint launched and left running (`BackendLauncher`'s
        `stop_leftover_processes`), so detection never finds it.
        """
        self._launcher.stop_leftover_processes()
        cache = self._cache
        backends = load_backends(cache)
        active_id = cache.get(Cache.ACTIVE_BACKEND)
        generator = choose_initial_generator(self._args.mode, self._args.dev, self._generators,
                                             is_pyinstaller_bundle(), self._args.server_url, backends, active_id)
        launch_entry = self._startup_launch_entry(generator, backends, active_id)
        self._offer_setup = self._args.mode == GENERATION_MODE_AUTO and not self._args.server_url \
            and generator is self._generators.null \
            and not any(self._launcher.is_launchable(entry) for entry in backends) \
            and not cache.get(Cache.SKIP_GENERATOR_SETUP_AT_STARTUP)
        if launch_entry is None:
            self.load_image_generator(generator)
            return
        self.load_image_generator(self._generators.null)
        self._launch_and_connect(launch_entry)

    def offer_setup_at_startup(self) -> None:
        """Opens the setup window on its add page with the startup footer, if `load_initial_generator` found no
        generator to use. Does nothing after the first call. `AppController` calls this once the main window shows."""
        if not self._offer_setup:
            return
        self._offer_setup = False
        self._open_setup_window(at_startup=True)

    def start_model_preset_offers(self) -> None:
        """Lets the Stable Diffusion generators offer a model's preset when it is selected without a pick
        (`ModelPresetOffers.start`). `AppController` calls this once startup is over."""
        for generator in (self._generators.sd_webui, self._generators.sd_comfyui):
            generator.preset_offers.start()

    def _startup_launch_entry(self, generator: ImageGenerator, backends: list[SavedBackend],
                              active_id: str) -> Optional[SavedBackend]:
        """Returns the saved entry `load_initial_generator` launches in place of loading `generator`, if any."""
        if self._args.server_url:
            return None
        if self._args.mode == GENERATION_MODE_COMFYUI:
            assert isinstance(generator, SDGenerator)
            entry = generator.backend_target.entry
            if entry is not None and self._launcher.starts_with_app(entry) and self._launcher.is_launchable(entry) \
                    and not _answers(generator.backend_target):
                return entry
            return None
        if generator is not self._generators.null or self._args.mode == GENERATION_MODE_NONE:
            return None
        for target in _auto_detect_targets('', backends, active_id):
            entry = target.entry
            if entry is not None and self._launcher.starts_with_app(entry) and self._launcher.is_launchable(entry):
                return entry
        return None

    def shutdown(self) -> None:
        """Cancels running installs and waits for them, and stops the installs IntraPaint started. `AppController`
        calls this on quit."""
        self._cancel_pending_connection()
        self._installer.shutdown()
        self._downloader.shutdown()
        self._launcher.shutdown()

    def load_backend(self, backend: SavedBackend) -> None:
        """Loads the Stable Diffusion generator of a saved entry's kind, connected to that entry."""
        generator = self._sd_generator(backend.kind)
        generator.set_backend_target(BackendTarget.for_entry(backend))
        self.load_image_generator(generator)

    def _sd_generator(self, kind: str) -> SDGenerator:
        """Returns the Stable Diffusion generator for a `saved_backends` kind."""
        return self._generators.sd_comfyui if kind == KIND_COMFYUI else self._generators.sd_webui

    def _use_backend_from_window(self, target: BackendTarget) -> None:
        """Loads the Stable Diffusion generator for a server chosen in the setup window, unless its install is
        starting."""
        if target.entry is None or not self._launcher.is_starting(target.entry.id):
            self._connect_soon(_PendingConnection(target, check_first=True))

    def _connect_soon(self, connection: _PendingConnection) -> None:
        """Shows in the setup window that a connection is starting, and makes it once the window has painted that. With
        the window hidden, connects at once. Replaces any connection not made yet."""
        self._cancel_pending_connection()
        window = self._setup_window
        self._pending_connection = connection
        if window is not None:
            window.show_connecting(row_key_for_target(connection.target))
        if window is not None and window.isVisible():
            self._connect_timer.start()
        else:
            self.run_pending_connection()

    def _cancel_pending_connection(self) -> None:
        """Drops the connection `_connect_soon` hasn't made yet, if any."""
        if self._pending_connection is None:
            return
        self._connect_timer.stop()
        self._pending_connection = None
        if self._setup_window is not None:
            self._setup_window.show_connecting_ended()

    def run_pending_connection(self) -> None:
        """Makes the connection `_connect_soon` scheduled, if any. `_connect_timer` calls this."""
        connection = self._pending_connection
        if connection is None:
            return
        self._connect_timer.stop()
        self._pending_connection = None
        if connection.login is not None:
            generator = self._sd_generator(connection.target.kind)
            assert isinstance(generator, SDWebUIGenerator)
            generator.set_next_login(*connection.login)
        if connection.check_first:
            self._launch_or_connect(connection.target)
        else:
            self._connect_backend(connection.target)
        if self._setup_window is not None:
            self._setup_window.show_connecting_ended()

    def _launch_or_connect(self, target: BackendTarget) -> None:
        """Loads the Stable Diffusion generator for a server, first launching its install if it has one and doesn't
        answer. On failure, the window shows why, and the previous generator loads again, at its previous server. A
        WebUI that needs a login isn't loaded: the window asks for the login."""
        entry = target.entry
        if entry is not None and self._launcher.is_launchable(entry):
            if not self._launcher.is_running(entry.id) and not _answers(target):
                self._launcher.stop_other_launches(entry.id)
                self._launch_and_connect(entry)
                return
        if target.kind == KIND_WEBUI and self._setup_window is not None \
                and probe_backend(target.kind, target.url).state == BackendState.LOGIN_REQUIRED:
            # The entry in use moved to this server, so the connection to its old address ends:
            if entry is not None and entry.id == self._active_entry_id():
                self.load_image_generator(self._generators.null)
            self._setup_window.show_login_required(row_key_for_target(target))
            return
        self._connect_backend(target)

    def _log_in_from_window(self, target: BackendTarget, username: str, password: str) -> None:
        """Loads the WebUI generator for a server, with a login the setup window checked."""
        self._connect_soon(_PendingConnection(target, login=(username, password)))

    def _connect_backend(self, target: BackendTarget) -> None:
        """Loads the Stable Diffusion generator for a server. On failure, the window shows why, and the previous
        generator loads again, at its previous server."""
        generator = self._sd_generator(target.kind)
        previous_target = generator.backend_target if self._generator is generator else None
        generator.set_backend_target(target)
        if self.load_image_generator(generator, show_errors=False):
            return
        reason = self._failure_reason(generator)
        if previous_target is not None and previous_target != target:
            generator.set_backend_target(previous_target)
            self.load_image_generator(generator)
        if self._setup_window is not None:
            self._setup_window.show_connection_error(row_key_for_target(target), reason)

    def _use_generator_from_window(self, generator: ImageGenerator) -> None:
        """Loads a generator chosen under the setup window's "Other". On failure, the window shows why."""
        if not self.load_image_generator(generator, show_errors=False) and self._setup_window is not None:
            self._setup_window.show_connection_error(self._setup_window.row_key_for_generator(generator),
                                                     self._failure_reason(generator))

    def _launch_and_connect(self, entry: SavedBackend) -> None:
        """Launches an entry's install, and loads its generator once it serves."""
        if self._launcher.launch(entry):
            self._connect_on_ready.add(entry.id)

    def _saved_entry(self, entry_id: str) -> Optional[SavedBackend]:
        return next((backend for backend in load_backends(self._cache) if backend.id == entry_id), None)

    def _active_entry_id(self) -> str:
        """Returns the saved entry id of the active generator's backend, or '' if it has none."""
        generator = self._generator
        entry = generator.backend_target.entry if isinstance(generator, SDGenerator) else None
        return '' if entry is None else entry.id

    def _start_from_window(self, entry_id: str) -> None:
        """Runs an entry's install without loading its generator."""
        entry = self._saved_entry(entry_id)
        if entry is not None:
            self._launcher.launch(entry)

    def _restart_from_window(self, entry_id: str) -> None:
        """Restarts an entry's install with its current settings. The backend in use loads again once it serves."""
        entry = self._saved_entry(entry_id)
        if entry is not None and self._launcher.restart(entry) and entry_id == self._active_entry_id():
            self._connect_on_ready.add(entry_id)

    def _stop_from_window(self, entry_id: str) -> None:
        """Stops an install IntraPaint started. Stopping the backend in use disconnects from it, which stops it."""
        self._connect_on_ready.discard(entry_id)
        pending = self._pending_connection
        if pending is not None and pending.target.entry is not None and pending.target.entry.id == entry_id:
            self._cancel_pending_connection()
        if entry_id == self._active_entry_id():
            self.load_image_generator(self._generators.null)
        else:
            self._launcher.stop(entry_id)

    def _launch_settings_changed(self, entry_id: str) -> None:
        """Shows whether an entry's running install needs a restart for its changed launch settings."""
        self._show_process_state(entry_id)

    def _running_changed(self, entry_id: str, _running: bool) -> None:
        self._show_process_state(entry_id)

    def _show_process_state(self, entry_id: str) -> None:
        """Shows in the setup window whether an entry's install runs, and whether it needs a restart."""
        if self._setup_window is None:
            return
        entry = self._saved_entry(entry_id)
        self._setup_window.show_process_state(entry_id, self._launcher.is_running(entry_id),
                                              entry is not None and self._launcher.needs_restart(entry))

    def _launch_started(self, entry_id: str) -> None:
        self._launch_failures.pop(entry_id, None)
        self._connect_failures.pop(entry_id, None)
        if self._setup_window is not None:
            self._setup_window.show_launch_started(entry_id)

    def _launch_output(self, entry_id: str, line: str) -> None:
        if self._setup_window is not None:
            self._setup_window.show_launch_output(entry_id, line)

    def _launch_finished(self, entry_id: str, result: WaitResult, message: str, log_tail: list[str]) -> None:
        """Connects to an install that started, unless the user has since chosen another backend, or shows why it didn't
        start in the setup window."""
        window = self._setup_window
        connect = entry_id in self._connect_on_ready
        self._connect_on_ready.discard(entry_id)
        if result == WaitResult.READY:
            if window is not None:
                window.show_launch_ended(entry_id)
            entry = self._saved_entry(entry_id)
            if entry is None:
                self._launcher.stop(entry_id)
            elif connect and self._pending_connection is None:
                self._connect_soon(_PendingConnection(BackendTarget.for_entry(entry)))
        elif result == WaitResult.CANCELLED:
            if window is not None:
                window.show_launch_ended(entry_id, stopped=True)
        else:
            logger.warning(f'Starting the install of backend {entry_id} failed: {message}')
            self._launch_failures[entry_id] = (message, log_tail)
            if window is not None:
                window.show_launch_failed(entry_id, message, log_tail)

    def _install_from_window(self, entry_id: str, plan: InstallPlan) -> None:
        """Runs an install plan the setup window confirmed for a saved entry, with the engine that made it."""
        engine = next((engine for engine in self._install_engines if engine.engine_id == plan.engine_id), None)
        if engine is None:
            logger.error(f'No install engine {plan.engine_id} for backend {entry_id}')
            return
        self._installer.install(entry_id, engine, plan)

    def _install_started(self, entry_id: str) -> None:
        if self._setup_window is not None:
            self._setup_window.show_install_started(entry_id)

    def _install_progress(self, entry_id: str, progress: InstallProgress) -> None:
        if self._setup_window is not None:
            self._setup_window.show_install_progress(entry_id, progress)

    def _install_finished(self, entry_id: str, outcome: InstallOutcome) -> None:
        if self._setup_window is not None:
            self._setup_window.show_install_finished(entry_id, outcome)

    def _download_from_window(self, entry_id: str, model: StarterModel) -> None:
        """Downloads a starter model into the install of a saved entry the setup window chose it for."""
        entry = self._saved_entry(entry_id)
        install_path = None if entry is None else entry_install_path(entry)
        if install_path is None:
            logger.error(f'Backend {entry_id} has no install to download {model.id} into')
            return
        self._downloader.download(entry_id, model, install_path)

    def _download_progress(self, entry_id: str, *_args) -> None:
        progress = self._downloader.progress(entry_id)
        if self._setup_window is not None and progress is not None:
            self._setup_window.show_download_progress(entry_id, progress)

    def _download_finished(self, entry_id: str, outcome: DownloadOutcome) -> None:
        """Shows how a download ended, and refreshes the model lists when it added a model to the connected
        backend."""
        if self._setup_window is not None:
            self._setup_window.show_download_finished(entry_id, outcome)
        generator = self._generator
        if outcome.result == DownloadResult.SUCCEEDED and isinstance(generator, SDGenerator) \
                and entry_id == self._active_entry_id():
            generator.refresh_model_lists()

    def _disconnect_from_window(self) -> None:
        """Switches to the null generator, for manual editing only."""
        self.load_image_generator(self._generators.null)

    @staticmethod
    def _failure_reason(generator: ImageGenerator) -> str:
        """Returns why a generator failed to load, falling back to a message naming it."""
        return generator.connection_error or GENERATOR_LOAD_ERROR_MESSAGE.format(
            generator_name=generator.get_display_name())

    def load_image_generator(self, generator: ImageGenerator, show_errors: bool = True) -> bool:
        """Unloads the active generator and loads `generator` in its place, returning whether `generator` loaded.

        Loading a Stable Diffusion generator sets `Cache.ACTIVE_BACKEND` to its target's `active_id`, if it has one.
        If `generator` fails to connect, the previous generator loads again. When there was none, or it was
        `generator` itself, the null generator loads. With `show_errors`, an error dialog explains the failure, and
        the setup window shows it too.
        """
        self._cancel_pending_connection()
        null_generator = self._generators.null
        last_generator = null_generator if self._generator is None else self._generator
        if self._generator is not None:
            self._window.dock(DockID.CONTROLNET).set_content(None)
            self._settings.detach_generator()
            self._menus.remove_commands(self._generator)
            self._commands.remove_commands(self._generator)
            self._generator.disconnect_or_disable()

        if not generator.configure_or_connect():
            if show_errors:
                message = rich_text_format(GENERATOR_LOAD_ERROR_MESSAGE, generator_name=generator.get_display_name())
                if generator.connection_error:
                    message += '<br/><br/>' + escape_rich_text(generator.connection_error)
                show_error_dialog(self._window, GENERATOR_LOAD_ERROR_TITLE, message)
            assert generator != null_generator
            reason = self._failure_reason(generator)
            self.load_image_generator(null_generator if last_generator == generator else last_generator, show_errors)
            if show_errors:
                self._record_connect_failure(generator, reason)
            return False
        self._generator = generator
        if isinstance(generator, SDGenerator) and generator.backend_target.active_id:
            self._cache.set(Cache.ACTIVE_BACKEND, generator.backend_target.active_id)
        if isinstance(generator, SDGenerator):
            self._connect_failures.pop(row_key_for_target(generator.backend_target), None)
        entry = generator.backend_target.entry if isinstance(generator, SDGenerator) else None
        self._launcher.stop_others('' if entry is None else entry.id)
        self._settings.attach_generator(generator)
        self._menus.add_commands(generator, insert_before=self._generation_menu.generator_anchor)
        self._commands.add_commands(generator)

        self._control_panel = generator.get_control_panel()
        if isinstance(self._control_panel, StableDiffusionPanel):
            # A generator keeps its panel, so each panel's signals connect once:
            if self._control_panel not in self._wired_panels:
                self._wired_panels.add(self._control_panel)
                self._control_panel.setup_requested.connect(self.show_generator_window)
                self._control_panel.settings_requested.connect(
                    held_weakly(partial(self._settings.show, STABLE_DIFFUSION_CONFIG_CATEGORY)))
                self._control_panel.controlnet_note.clicked.connect(held_weakly(self._open_controlnet_dock))
        self._window.dock(DockID.GENERATION).set_content(self._control_panel)
        self._window.dock(DockID.CONTROLNET).set_content(generator.get_controlnet_panel())
        self._watch_controlnet_badge()
        if self._setup_window is not None:
            self._setup_window.mark_active_generator(generator)
        self.generator_changed.emit(generator)
        return True

    def _record_connect_failure(self, generator: ImageGenerator, reason: str) -> None:
        """Shows in the setup window why a Stable Diffusion generator failed to connect, or keeps the reason for a
        window opened later."""
        key = row_key_for_target(generator.backend_target) if isinstance(generator, SDGenerator) else ''
        if key == '':
            return
        if self._setup_window is None:
            self._connect_failures[key] = reason
        else:
            self._setup_window.show_connection_error(key, reason)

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
        """Shows the generator setup window. Its "Other" section lists the test generator only with `--dev` or while
        it's active."""
        self._open_setup_window()

    def _open_setup_window(self, at_startup: bool = False) -> None:
        """Builds the setup window if needed and shows it, on the add page with its startup footer if `at_startup`
        is set."""
        assert self._generator is not None
        generators = self._generators
        if self._setup_window is None:
            starter_models = () if self._manifest is None else self._manifest.models
            model_bases = {} if self._manifest is None else self._manifest.model_bases
            legacy = [generator for generator in (generators.glid_local, generators.glid_web) if generator is not None]
            dev = [generators.test] if self._args.dev or self._generator == generators.test else []
            self._setup_window = GeneratorSetupWindow(self._cache, [generators.sd_webui, generators.sd_comfyui], legacy,
                                                      dev, self._window_task_runner, self._app_config,
                                                      self._install_engines, starter_models, model_bases)
            self._setup_window.use_backend_requested.connect(self._use_backend_from_window)
            self._setup_window.login_accepted.connect(self._log_in_from_window)
            self._setup_window.use_generator_requested.connect(self._use_generator_from_window)
            self._setup_window.disconnect_requested.connect(self._disconnect_from_window)
            self._setup_window.stop_requested.connect(self._stop_from_window)
            self._setup_window.start_requested.connect(self._start_from_window)
            self._setup_window.restart_requested.connect(self._restart_from_window)
            self._setup_window.launch_settings_changed.connect(self._launch_settings_changed)
            self._setup_window.install_requested.connect(self._install_from_window)
            self._setup_window.cancel_install_requested.connect(self._installer.cancel)
            self._setup_window.download_model_requested.connect(self._download_from_window)
            self._setup_window.cancel_download_requested.connect(self._downloader.cancel)
            self._setup_window.add_page().skip_at_startup_changed.connect(self._save_skip_at_startup)
            self._replay_launches(self._setup_window)
        self._setup_window.mark_active_generator(self._generator)
        if at_startup:
            self._setup_window.show_add_page()
            skip_at_startup = self._cache.get(Cache.SKIP_GENERATOR_SETUP_AT_STARTUP)
            self._setup_window.add_page().set_startup_footer(True, skip_at_startup)
        if not self._setup_window.isVisible():
            self._place_window(self._setup_window)
        raise_window(self._setup_window)

    def _save_skip_at_startup(self, skip: bool) -> None:
        self._cache.set(Cache.SKIP_GENERATOR_SETUP_AT_STARTUP, skip)

    def _replay_launches(self, window: GeneratorSetupWindow) -> None:
        """Shows installs, launches and failed connections from before the setup window existed: their output, an
        install's latest step, whether a launch is starting or failed, and why a connection failed."""
        for entry in load_backends(self._cache):
            if self._installer.is_installing(entry.id):
                window.show_install_started(entry.id)
                progress = self._installer.progress(entry.id)
                step = list(InstallStepId)[0] if progress is None else progress.step
                for line in self._installer.output(entry.id):
                    window.show_install_progress(entry.id, InstallProgress(step, None, line))
                if progress is not None:
                    window.show_install_progress(entry.id, InstallProgress(step, progress.fraction, None))
            self._download_progress(entry.id)
            for line in self._launcher.output(entry.id):
                window.show_launch_output(entry.id, line)
            if self._launcher.is_running(entry.id):
                self._show_process_state(entry.id)
            if self._launcher.is_starting(entry.id):
                window.show_launch_started(entry.id)
            elif entry.id in self._launch_failures:
                window.show_launch_failed(entry.id, *self._launch_failures[entry.id])
        for key, reason in self._connect_failures.items():
            window.show_connection_error(key, reason)

    def edit_generation_resolution(self) -> None:
        """Opens the Image generation dock in its tab group, and focuses its resolution field."""
        self._window.dock(DockID.GENERATION).set_open(True)
        if isinstance(self._control_panel, StableDiffusionPanel):
            self._control_panel.reveal_resolution()

    def _watch_controlnet_badge(self) -> None:
        """Shows the number of enabled ControlNet units as the ControlNet dock's badge, and keeps it current. Outside
        Inpaint mode, enabled inpainting units make it a caution badge, since requests skip them.

        While the ControlNet dock is removed, the Image Generation panel's `ControlNetNote` shows the same count, and
        clicking it opens the dock.
        """
        dock = self._window.dock(DockID.CONTROLNET)
        generator = self._generator
        keys = generator.get_controlnet_unit_cache_keys() if isinstance(generator, SDGenerator) \
            and generator.get_controlnet_panel() is not None else []
        cache = self._cache
        panel = self._control_panel
        note = panel.controlnet_note if isinstance(panel, StableDiffusionPanel) else None

        def _update(*_args) -> None:
            inpainting = cache.get(Cache.EDIT_MODE) == EDIT_MODE_INPAINT
            enabled, skipped = count_enabled_units([cache.get(key) for key in keys], inpainting)
            note_text = ''
            if enabled == 0:
                dock.set_badge('')
            elif skipped > 0:
                tooltip = _tr('ControlNet: %n of {enabled} enabled unit(s) skipped. Inpainting units only apply in '
                              'Inpaint mode.', 'Tooltip of the ControlNet rail button', skipped)
                dock.set_badge(CONTROLNET_BADGE_SKIPPED, tooltip.format(enabled=enabled), caution=True)
                note_text = _tr('ControlNet: %n unit(s) skipped', 'Note in the Image Generation panel', skipped)
            else:
                dock.set_badge(str(enabled), _tr('ControlNet: %n unit(s) on',
                                                 'Tooltip of the ControlNet rail button', enabled))
                note_text = dock.badge_tooltip
            if note is not None:
                note.set_note(note_text if dock.is_removed else '', dock.badge_tooltip, dock.badge_caution)

        for key in [*keys, Cache.EDIT_MODE]:
            cache.connect(dock, key, _update)
        if self._controlnet_removed_update is not None:
            dock.removed_changed.disconnect(self._controlnet_removed_update)
        self._controlnet_removed_update = _update
        dock.removed_changed.connect(_update)
        _update()

    def _open_controlnet_dock(self) -> None:
        """Opens the ControlNet dock, floating if it is removed."""
        self._window.dock(DockID.CONTROLNET).set_open(True)
