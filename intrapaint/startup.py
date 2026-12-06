"""Starts IntraPaint: parses arguments, sets up logging, Qt and translation, then runs the editor or a standalone mode.

`main` is the application's entry point. `IntraPaint.py` calls it after building the compiled `image_fill` module. The
order inside `main` matters: Qt's message handler, logging, `QApplication`, the `AppContext` and the translation are set
up before the editor's modules import, because importing most of `intrapaint/` constructs `AppConfig`, which needs the
`QApplication`, and module-level `_tr` calls need the translator (`intrapaint/util/translation.py`). Keep the
`intrapaint` imports that load the editor inside `main` or the functions it calls.
"""
import atexit
import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler
from typing import Optional

from PySide6.QtCore import QObject, QEvent, QtMsgType, qFormatLogMessage, qInstallMessageHandler
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen, QWidget, QDialog, QLabel, QMenu

from intrapaint.app_context import AppContext, install_context, installed_context
from intrapaint.util.arg_parser import build_arg_parser
from intrapaint.util.optional_import import check_import
from intrapaint.util.pyinstaller import is_pyinstaller_bundle
from intrapaint.util.shared_constants import (TIMELAPSE_MODE_FLAG, PROJECT_DIR, RESOURCES_DIR,
                                              LOG_FILE_PATH, DEBUG_CURSOR_ENV_VAR)
from intrapaint.util.translation import install_translation, resolve_language, saved_language_setting
from intrapaint.util.visual.geometry_utils import get_scaled_placement

logger = logging.getLogger(__name__)

_MODE_OPTION_HELP_BASE = ('Set how image generation operations should be completed. \nOptions:\n'
                          '"auto": Attempt to guess at the most appropriate image generation mode.\n'
                          '"stable-diffusion-webui": Image generation through the Stable-Diffusion-WebUI API.\n'
                          '"comfyui": Image generation through the ComfyUI API.\n'
                          '"glid-api": Image generation through IntraPaint\'s GLID-3-XL server script.\n'
                    '"none": No AI image generation capabilities, manual editing only.\n')
MODE_OPTION_HELP = _MODE_OPTION_HELP_BASE if is_pyinstaller_bundle() else (
    _MODE_OPTION_HELP_BASE + '"glid-local": Handle inpainting on the local machine (requires a GPU with ~10GB VRAM).\n'
                             '"mock": No actual inpainting performed, for UI testing only')

# Qt's Wayland platform plugin warns whenever anything grabs the mouse on a window that isn't a popup, since Wayland
# only allows that for popups. QDockWidget's own drag-and-drop does this when floating a dock (e.g. dragging its
# title bar), which is expected there, not an IntraPaint bug. Qt logs it with a plain, uncategorized qWarning(), so it
# can't be filtered through QT_LOGGING_RULES; install a message handler that drops just this one message by text,
# passing everything else through with Qt's own formatting:
_SUPPRESSED_QT_MESSAGES = ('This plugin supports grabbing the mouse only for popup windows',)


def _filtered_qt_message_handler(msg_type: QtMsgType, context, message: str) -> None:
    """Reproduces Qt's default message handling, except for the suppressed messages above."""
    if any(suppressed in message for suppressed in _SUPPRESSED_QT_MESSAGES):
        return
    stream = sys.stdout if msg_type in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg) else sys.stderr
    print(qFormatLogMessage(msg_type, context, message), file=stream)


def _exit_log() -> None:
    """Log when IntraPaint exits under normal circumstances."""
    logger.info('IntraPaint exiting now.')


def build_parser():
    """Returns the argument parser for the IntraPaint command line."""
    parser = build_arg_parser(include_edit_params=False, include_model_defaults=False)
    parser.add_argument('--mode', type=str, required=False, default='auto', help=MODE_OPTION_HELP)
    parser.add_argument('--init_edit_image', type=str, required=False, default=None,
                        help='initial image to edit')
    parser.add_argument('--edit_width', type=int, required=False, default=256,
                        help='width of the edit image in the generation frame (need to be multiple of 8)')

    parser.add_argument('--edit_height', type=int, required=False, default=256,
                        help='height of the edit image in the generation frame (need to be multiple of 8)')
    parser.add_argument(TIMELAPSE_MODE_FLAG, action='store_true',
                        help='makes minor changes to UI to simplify recording smooth timelapse editing footage')
    parser.add_argument('--cursor_debug', action='store_true')
    parser.add_argument('--metadata', type=str, nargs='?', const='', default=None, metavar='IMAGE',
                        help='open only the metadata window, to view and edit the metadata of IMAGE without opening '
                             'the editor. Without IMAGE, a file dialog asks for one.')
    parser.add_argument('--print', dest='print_metadata', action='store_true',
                        help='with --metadata IMAGE, print the metadata of IMAGE and exit, without opening a window')
    parser.add_argument('--server_url', type=str, required=False, default='',
                        help='Image generation server URL (web mode only. If not provided and mode=web or stable, you'
                             ' will be prompted for a URL on launch.')
    parser.add_argument('--fast_ngrok_connection', type=str, required=False, default='',
                        help='If true, connection rates will not be limited when using ngrok. This may cause rate '
                             'limiting if running in web mode without a paid account.')
    parser.set_defaults(timelapse_mode=False)
    return parser


def _setup_logging(verbose: bool, print_only: bool) -> None:
    """Logs to the rotating log file, and to stdout as well if `verbose` is set."""
    log_file_handler = RotatingFileHandler(LOG_FILE_PATH, maxBytes=20000000, backupCount=3)
    log_file_handler.setLevel(logging.INFO)
    log_formatter = logging.Formatter('%(asctime)s: %(levelname)s: %(name)s: %(message)s')
    log_file_handler.setFormatter(log_formatter)
    handlers: list[logging.Handler] = [log_file_handler]
    if verbose:
        stdout_handler = logging.StreamHandler(sys.stdout)
        stdout_handler.setLevel(logging.INFO)
        stdout_handler.setFormatter(logging.Formatter('#%(levelname)s: %(name)s:  %(message)s'))
        handlers.append(stdout_handler)
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    if not print_only:  # --print output is the metadata alone, so it can be piped.
        print(f'Logs will be saved at {LOG_FILE_PATH}')
    atexit.unregister(_exit_log)
    atexit.register(_exit_log)


def _add_glid_import_paths() -> None:
    """If relevant directories exist, updates paths for GLID-3-XL dependencies. Does nothing in a bundle."""
    if is_pyinstaller_bundle():
        return
    if not check_import('ldm'):
        expected_ldm_path = f'{PROJECT_DIR}/latent-diffusion'
        if os.path.exists(expected_ldm_path):
            sys.path.append(expected_ldm_path)
    else:
        expected_ldm_path = PROJECT_DIR

    # Newer versions of pytorch-lightning changed the location of one needed dependency, but latent-diffusion was
    # never updated. This only requires a single minor update, so make that change here if necessary:
    updated_file_path = f'{expected_ldm_path}/ldm/models/diffusion/ddpm.py'
    if os.path.exists(updated_file_path):
        with open(updated_file_path, 'r+', encoding='utf-8') as module_file:
            lines = module_file.readlines()
            for i, line in enumerate(lines):
                if 'from pytorch_lightning.utilities.distributed import rank_zero_only' in line:
                    lines[i] = 'from pytorch_lightning.utilities.rank_zero import rank_zero_only'
                    module_file.seek(0)
                    module_file.writelines(lines)
                    module_file.truncate()
                    break

    if not check_import('taming'):
        expected_taming_path = f'{PROJECT_DIR}/taming-transformers'
        if os.path.exists(expected_taming_path):
            sys.path.append(expected_taming_path)


def _install_window_event_filter(app: QApplication) -> QObject:
    """Crashes whenever a window appears that's not in the list of expected window types, and returns the filter.

    If a QWidget isn't properly assigned to a parent or hidden after being removed, it will pop up as a new window.
    If the problem is addressed relatively quickly but not quickly enough to prevent this, we end up with tiny
    windows that appear for an instant and then disappear.  This is undesirable, and tricky to debug. In dev mode,
    this causes an immediate crash whenever one of these invalid windows shows up, making it much easier to fix them.
    Imports the editor's windows, so call it only after the setup `main` describes.
    """
    # pylint: disable=import-outside-toplevel
    from intrapaint.ui.modal.image_filter_modal import ImageFilterModal
    from intrapaint.ui.modal.image_scale_modal import ImageScaleModal
    from intrapaint.ui.modal.login_modal import LoginModal
    from intrapaint.ui.modal.new_image_modal import NewImageModal
    from intrapaint.ui.modal.resize_canvas_modal import ResizeCanvasModal
    from intrapaint.ui.modal.settings_modal import SettingsModal
    from intrapaint.ui.panel.layer_ui.layer_panel import LayerPanel
    from intrapaint.ui.window.extra_network_window import ExtraNetworkWindow
    from intrapaint.ui.window.generator_setup_window import GeneratorSetupWindow
    from intrapaint.ui.window.main_window import MainWindow
    from intrapaint.ui.window.navigation_window import NavigationWindow
    from intrapaint.ui.window.prompt_style_window import PromptStyleWindow
    print('Enabling invalid window debugging')

    class WindowEventFilter(QObject):
        """Crash whenever a window appears that's not in the list of expected window types"""

        def eventFilter(self, obj, event):
            """Check for appropriate top-level ShowEvents, consume no events."""
            if not isinstance(obj, QWidget) or isinstance(obj, (QSplashScreen, QDialog, MainWindow, NavigationWindow,
                                                                ExtraNetworkWindow, GeneratorSetupWindow, LayerPanel,
                                                                PromptStyleWindow, ImageFilterModal, ImageScaleModal,
                                                                LoginModal, NewImageModal, ResizeCanvasModal, QMenu,
                                                                SettingsModal)):
                return False
            # noinspection SpellCheckingInspection
            if isinstance(obj, QLabel) and obj.objectName() == 'qtooltip_label':
                return False
            if event.type() == QEvent.Type.Show and obj.parentWidget() is None:
                print(f'unexpected window: {obj} at {obj.geometry()}')
                traceback.print_stack()
                sys.exit(1)
            return False

    event_filter = WindowEventFilter()
    app.installEventFilter(event_filter)
    return event_filter


def _show_splash_screen(app: QApplication) -> QSplashScreen:
    """Shows the Qt splash screen and returns it."""
    splash_screen_image = QPixmap(f'{RESOURCES_DIR}/IntraPaint_banner.jpg')
    screen = app.primaryScreen()
    splash_screen_bounds = get_scaled_placement(screen.geometry(), splash_screen_image.size(), 10)
    splash_screen_image = splash_screen_image.scaled(splash_screen_bounds.size())
    splash_screen = QSplashScreen(screen, splash_screen_image)
    splash_screen.setGeometry(splash_screen_bounds)
    splash_screen.show()
    splash_screen.raise_()
    app.processEvents()
    return splash_screen


def main(argv: Optional[list[str]] = None) -> int:
    """Runs IntraPaint with the command line arguments `argv` (default `sys.argv[1:]`), and returns the exit code.

    Reuses the existing `QApplication` and installed `AppContext` if there are any.
    """
    # pylint: disable=import-outside-toplevel
    args = build_parser().parse_args(argv)
    if args.cursor_debug:
        os.environ[DEBUG_CURSOR_ENV_VAR] = 'True'
    qInstallMessageHandler(_filtered_qt_message_handler)
    _setup_logging(args.verbose, args.print_metadata)

    app = QApplication.instance() or QApplication(sys.argv)
    # The context that owns every global service (intrapaint/app_context.py). Services construct on first use, which
    # needs the QApplication.
    context = installed_context()
    if context is None:
        context = AppContext()
        install_context(context)

    # close pyinstaller splash screen, if running from bundled executable:
    try:
        # noinspection PyUnresolvedReferences
        import pyi_splash
        pyi_splash.close()
    except ImportError:
        pass  # Not using the pyinstaller bundle

    # Load the chosen translation (intrapaint/util/translation.py explains why this happens before most imports). The
    # translators must stay referenced while they are installed:
    ui_language = resolve_language(saved_language_setting())
    logger.info(f'UI language: {ui_language}')
    translators = install_translation(app, ui_language)

    if args.metadata is not None or args.print_metadata:
        # The standalone metadata mode skips the splash screen, the editor and the generators. Its imports stay light,
        # see intrapaint/ui/metadata_mode.py:
        from intrapaint.config.application_config import AppConfig
        from intrapaint.config.cache import Cache
        from intrapaint.ui.metadata_mode import run_metadata_mode
        return run_metadata_mode(app, args.metadata or '', args.print_metadata, context.service(AppConfig),
                                 context.service(Cache))

    splash_screen = _show_splash_screen(app)
    _add_glid_import_paths()

    # libmypaint loads before the imports below, since importing the MyPaint brush tool reads its setting table:
    from intrapaint.config.a1111_config import A1111Config
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.config.key_config import KeyConfig
    from intrapaint.image.mypaint.libmypaint import init_libmypaint
    app_config, cache = context.service(AppConfig), context.service(Cache)
    key_config, a1111_config = context.service(KeyConfig), context.service(A1111Config)
    init_libmypaint(app_config)
    key_config.validate_keybindings(app_config)

    # These imports need to be delayed until after QApplication creation, logging setup, translation, and import path
    # tweaks.
    from intrapaint.controller.app_controller import AppController
    from intrapaint.ui.modal.modal_utils import show_error_dialog

    event_filter = _install_window_event_filter(app) if args.dev else None
    try:
        controller = AppController(args, app_config, cache, key_config, a1111_config)
        splash_screen.finish(controller.menu_window)
        controller.start_app()
    except Exception as err:
        logger.exception('main crashed, error: %s', err)
        show_error_dialog(None, title='IntraPaint failed to start', error=err)
        raise err
    finally:
        del event_filter, translators  # Both must stay referenced until the event loop ends.
    return 0
