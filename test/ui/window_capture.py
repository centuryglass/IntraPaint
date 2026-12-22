"""Captures IntraPaint's secondary windows: dialogs, message boxes and the windows opened from menus.

`scripts/capture_ui.py --windows` saves these as images for review, and `window_capture_test.py` checks that every
scene builds and renders. Panel and main window captures are in `test/ui/panel_capture.py`.

- Each `WindowScene` builds its window from a mock-mode `AppController`, filled with sample content where the real
  window would show backend data (LoRA models, prompt styles, upscaling models).
- Message boxes come from the `modal_utils` helpers the app calls, with `QMessageBox.exec` patched to hand the box back
  unopened, so each capture shows the box those helpers build. There is one scene per form of message box, not one
  per message.
- A window is captured at the size the app opens it at (`opened`), its minimum size hint where that differs, and for
  resizable windows a large size. A top-level window can't be sized below its minimum, so captures report the size
  they got.
- The Generated image selector and the GLID-3-XL quick edit window are out of scope: the first is covered by panel
  captures, and the last is legacy.
"""
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field
import json
from typing import Callable, Iterator, Optional, TYPE_CHECKING
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSize
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QMessageBox, QScrollArea, QWidget

from test.ui.panel_capture import WINDOW_SIZES, _settle_layouts

if TYPE_CHECKING:
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.config.key_config import KeyConfig
    from intrapaint.controller.app_controller import AppController

# A resizable window's large capture size, as a fraction of `LARGE_MAIN_WINDOW`:
LARGE_WINDOW_SCALE = 0.8
LARGE_MAIN_WINDOW = WINDOW_SIZES['full_hd']
SAMPLE_IMAGE_SIZE = QSize(512, 384)


def _scaled(size: QSize, scale: float) -> QSize:
    return QSize(round(size.width() * scale), round(size.height() * scale))


@dataclass(frozen=True)
class WindowScene:
    """A secondary window to capture: its name, and a function that builds it from a mock-mode AppController.

    `opened` returns the size the app opens the window at, by default its size hint. A `resizable` scene is also
    captured at a large size, and a `full_content` scene at the opened width, tall enough that its visible scroll
    area doesn't scroll (`full_content_size`). `build` runs inside the context manager `context` returns, and so does the capture.
    """
    name: str
    build: Callable[['AppController'], QWidget]
    opened: Callable[[QWidget], QSize] = field(default=lambda window: window.sizeHint())
    resizable: bool = False
    full_content: bool = False
    context: Callable[[], AbstractContextManager] = nullcontext

    def sizes(self, window: QWidget) -> dict[str, QSize]:
        """Returns the sizes to capture the window at, by size name, leaving out a minimum size equal to the opened
        size."""
        sizes = {'opened': self.opened(window)}
        minimum = window.minimumSizeHint().expandedTo(QSize(1, 1))
        if minimum != sizes['opened']:
            sizes['minimum'] = minimum
        if self.resizable:
            sizes['large'] = _scaled(LARGE_MAIN_WINDOW, LARGE_WINDOW_SCALE)
        if self.full_content:
            sizes['full_content'] = full_content_size(window, sizes['opened'])
        return sizes


def full_content_size(window: QWidget, size: QSize) -> QSize:
    """Returns `size` made tall enough that the window's visible scroll areas show all of their content."""
    capture_window(window, size)
    extra = 0
    for scroll_area in window.findChildren(QScrollArea):
        content = scroll_area.widget()
        if content is not None and scroll_area.isVisibleTo(window):
            extra = max(extra, content.sizeHint().height() - scroll_area.viewport().height())
    return QSize(size.width(), size.height() + max(extra, 0))


def capture_window(window: QWidget, size: QSize) -> QImage:
    """Resizes and shows a window without entering its event loop, settles its layouts and returns a render of it.

    Showing a modal dialog with `show` doesn't block, unlike `exec`.
    """
    window.resize(size)
    window.show()
    _settle_layouts(window)
    return window.grab().toImage()


def release_window(window: QWidget) -> None:
    """Hides a captured window and schedules it for deletion, unless it is the controller's own."""
    window.hide()
    if window.parentWidget() is None and not getattr(window, '_capture_keep', False):
        window.deleteLater()


# ---------------------------------------------------------------------------------------------------------------------
# Message boxes
# ---------------------------------------------------------------------------------------------------------------------


def _message_box(show: Callable[[], object]) -> QMessageBox:
    """Runs a `modal_utils` helper with `QMessageBox.exec` patched to keep the box, and returns the box it built."""
    boxes: list[QMessageBox] = []

    def _keep(box: QMessageBox, *_args) -> int:
        boxes.append(box)
        return QMessageBox.StandardButton.Cancel.value

    with patch.object(QMessageBox, 'exec', _keep):
        show()
    assert len(boxes) == 1, f'expected one message box, got {len(boxes)}'
    return boxes[0]


def _error_box(_controller: 'AppController') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.image.layers.layer_stack import ERROR_TITLE_MERGE_FAILED
    from intrapaint.image.layers.merge_ops import ERROR_MESSAGE_GROUP_MERGE_BLOCKED
    from intrapaint.ui.modal.modal_utils import show_error_dialog
    return _message_box(lambda: show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, ERROR_MESSAGE_GROUP_MERGE_BLOCKED))


def _warning_box(_controller: 'AppController', app_config: 'AppConfig') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.application_config import AppConfig
    from intrapaint.controller.image_io import ALPHA_NOT_SAVED_MESSAGE, ALPHA_NOT_SAVED_TITLE
    from intrapaint.ui.modal.modal_utils import show_warning_dialog
    message = ALPHA_NOT_SAVED_MESSAGE.format(alpha_formats='PNG, WEBP, ORA, TIFF')
    return _message_box(lambda: show_warning_dialog(None, ALPHA_NOT_SAVED_TITLE, message,
                                                    AppConfig.WARN_BEFORE_RGB_SAVE, app_config))


def _confirm_box(_controller: 'AppController') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.controller.image_io import LARGE_ANIMATION_BUTTON, LARGE_ANIMATION_TITLE, large_animation_message
    from intrapaint.ui.modal.modal_utils import request_confirmation
    message = large_animation_message(480).format(file_name='walk_cycle.gif', size_gb=1.4)
    return _message_box(lambda: request_confirmation(None, LARGE_ANIMATION_TITLE, message, None, None,
                                                     QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No,
                                                     confirm_label=LARGE_ANIMATION_BUTTON))


def _confirm_remember_box(_controller: 'AppController', app_config: 'AppConfig') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.application_config import AppConfig
    from intrapaint.controller.image_io import MESSAGE_CONFIRM_METADATA_INIT, TITLE_CONFIRM_METADATA_INIT
    from intrapaint.ui.modal.modal_utils import request_confirmation
    return _message_box(lambda: request_confirmation(None, TITLE_CONFIRM_METADATA_INIT, MESSAGE_CONFIRM_METADATA_INIT,
                                                     AppConfig.ALWAYS_INIT_METADATA_ON_SAVE, app_config,
                                                     QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No))


def _discard_box(_controller: 'AppController') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.controller.app_controller import CONFIRM_QUIT_BUTTON
    from intrapaint.ui.modal.modal_utils import request_unsaved_changes_choice
    return _message_box(lambda: request_unsaved_changes_choice(None, 'portrait.ora', CONFIRM_QUIT_BUTTON))


def _bug_report_box(_controller: 'AppController') -> QWidget:
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.util.qtexcepthook import QtExceptHook
    hook = QtExceptHook()
    box = hook._dialog
    box.setDetailedText('Traceback (most recent call last):\n  File "example.py", line 1, in <module>\n'
                        'ValueError: example')
    return box


# ---------------------------------------------------------------------------------------------------------------------
# Dialogs and windows
# ---------------------------------------------------------------------------------------------------------------------


def _sample_image(size: QSize = SAMPLE_IMAGE_SIZE) -> QImage:
    """Returns a colorful gradient, so filter and canvas previews show what they change."""
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    horizontal = QLinearGradient(QPoint(0, 0), QPoint(size.width(), 0))
    for stop, color in ((0.0, '#d04040'), (0.33, '#e0c040'), (0.66, '#40a060'), (1.0, '#4060d0')):
        horizontal.setColorAt(stop, QColor(color))
    painter.fillRect(image.rect(), horizontal)
    vertical = QLinearGradient(QPoint(0, 0), QPoint(0, size.height()))
    vertical.setColorAt(0.0, QColor(255, 255, 255, 0))
    vertical.setColorAt(1.0, QColor(0, 0, 0, 200))
    painter.fillRect(image.rect(), vertical)
    painter.end()
    return image


def _with_sample_image(controller: 'AppController') -> None:
    """Gives the controller's active layer the sample image, once per controller."""
    # pylint: disable=protected-access
    layer = controller._image_stack.active_layer
    if getattr(controller, '_capture_has_sample_image', False) or not hasattr(layer, 'set_image'):
        return
    layer.set_image(_sample_image(controller._image_stack.size))
    setattr(controller, '_capture_has_sample_image', True)


def _settings_modal(controller: 'AppController', app_config: 'AppConfig', category: str) -> QWidget:
    """Returns the controller's settings modal on one category, with the Stable Diffusion settings a generator adds."""
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.application_config import AppConfig
    from intrapaint.controller.image_generation.sd_generator import STABLE_DIFFUSION_CONFIG_CATEGORY
    modal = controller._settings.modal
    if not getattr(modal, '_capture_has_sd', False):
        modal.load_from_config(app_config, [STABLE_DIFFUSION_CONFIG_CATEGORY])
        setattr(modal, '_capture_has_sd', True)
    controller._settings.refresh_settings()
    modal.select_category(category)
    setattr(modal, '_capture_keep', True)
    return modal


def _untranslated_categories(app_config: 'AppConfig', key_config: 'KeyConfig') -> dict[str, str]:
    """Maps each settings category title, as the modal shows it, to the category the config definition names."""
    # pylint: disable=import-outside-toplevel
    import json
    from intrapaint.config.application_config import AppConfig, CONFIG_DEFINITIONS as APP_DEFINITIONS
    from intrapaint.config.key_config import KeyConfig, CONFIG_DEFINITIONS as KEY_DEFINITIONS
    categories: dict[str, str] = {}
    for config, path in ((app_config, APP_DEFINITIONS), (key_config, KEY_DEFINITIONS)):
        with open(path, encoding='utf-8') as file:
            definitions = json.load(file)
        for key, definition in definitions.items():
            categories.setdefault(config.get_category(key), definition['category'])
    return categories


def _settings_scenes(controller: 'AppController', app_config: 'AppConfig',
                     key_config: 'KeyConfig') -> list[WindowScene]:
    """Returns one scene per settings category, named from the category's untranslated name so names match across
    capture languages."""
    # pylint: disable=protected-access
    modal = _settings_modal(controller, app_config, '')
    untranslated = _untranslated_categories(app_config, key_config)
    scenes = []
    for category in modal.categories():
        raw = untranslated.get(category, category)
        name = 'settings_' + ''.join(char if char.isalnum() else '_' for char in raw.lower())
        scenes.append(WindowScene(name, lambda c, cat=category: _settings_modal(c, app_config, cat),
                                  resizable=True, full_content=True))
    return scenes


def _generator_setup(controller: 'AppController', cache: 'Cache') -> QWidget:
    """Returns the generator window as `GeneratorManager.show_generator_window` builds it, with three saved backends
    in each status, the test generator under Other, and the unreachable backend selected, since its status detail is
    the longest."""
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.cache import Cache
    from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI, SavedBackend
    from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
    from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
    generators = controller._generators.generators
    backends = [SavedBackend.create(KIND_COMFYUI, 'http://192.168.1.20:8188'),
                SavedBackend.create(KIND_WEBUI, 'http://studio:7861'),
                SavedBackend.create(KIND_COMFYUI, 'http://render-box:8190')]
    cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
    window = GeneratorSetupWindow(cache, [generators.sd_webui, generators.sd_comfyui], [generators.glid_web],
                                  [generators.test], lambda _work, _done: None)
    window.mark_active_generator(generators.null)
    window._apply_poll_results([
        (backends[0].id, BackendStatus(BackendState.REACHABLE)),
        (backends[1].id, BackendStatus(BackendState.LOGIN_REQUIRED)),
        (backends[2].id, BackendStatus(BackendState.UNREACHABLE, 'Nothing answered at http://render-box:8190.'))])
    window.select_row(backends[2].id)
    return window


def _generator_setup_login(controller: 'AppController', cache: 'Cache') -> QWidget:
    """Returns the generator window on a WebUI that rejected a login."""
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.cache import Cache
    from intrapaint.config.saved_backends import KIND_WEBUI, SavedBackend
    from intrapaint.controller.image_generation.backend_status import LOGIN_REJECTED_REASON
    from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
    generators = controller._generators.generators
    entry = SavedBackend.create(KIND_WEBUI, 'http://studio:7861')
    cache.set(Cache.BACKENDS, [entry.to_json()])
    window = GeneratorSetupWindow(cache, [generators.sd_webui, generators.sd_comfyui], [generators.glid_web], [],
                                  lambda _work, _done: None)
    window.mark_active_generator(generators.null)
    window._row_states[entry.id].login_error = LOGIN_REJECTED_REASON
    window.show_login_required(entry.id)
    window.backend_page().login_row().username_field.setText('artist')
    return window


def _generator_setup_launch(controller: 'AppController', cache: 'Cache') -> QWidget:
    """Returns the generator window on a launchable ComfyUI install that IntraPaint runs with older launch settings,
    with its Launch section open."""
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.cache import Cache
    from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
    from intrapaint.controller.image_generation.backend_detection import CheckResult
    from intrapaint.controller.image_generation.backend_install.managed_comfyui import InstallOwner, install_dict
    from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
    from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
    generators = controller._generators.generators
    entry = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8189')
    entry.name = 'ComfyUI'
    entry.install = install_dict('/home/user/ComfyUI', ['/home/user/ComfyUI/venv/bin/python', 'main.py'], 8189,
                                 InstallOwner.USER)
    entry.install['extra_args'] = ['--lowvram', '--preview-method', 'auto']
    cache.set(Cache.BACKENDS, [entry.to_json()])
    window = GeneratorSetupWindow(cache, [generators.sd_webui, generators.sd_comfyui], [generators.glid_web], [],
                                  lambda _work, _done: None)
    window.mark_active_generator(generators.null)
    window._apply_poll_results([(entry.id, BackendStatus(BackendState.REACHABLE))])
    window._apply_check((entry.id, entry.url, CheckResult(True)))
    window.show_process_state(entry.id, True, True)
    window.select_row(entry.id)
    return window


def _generator_setup_empty(controller: 'AppController', cache: 'Cache') -> QWidget:
    """Returns the generator window with no saved backends, on its add page, after a failed connection."""
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.cache import Cache
    from intrapaint.controller.image_generation.backend_status import DetectedBackend
    from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
    generators = controller._generators.generators
    cache.set(Cache.BACKENDS, [])
    window = GeneratorSetupWindow(cache, [generators.sd_webui, generators.sd_comfyui], [generators.glid_web], [],
                                  lambda _work, _done: None)
    window.mark_active_generator(generators.null)
    add_page = window.add_page()
    add_page.url_field.setText('http://192.168.1.20:8188')
    add_page._apply_detected(('http://192.168.1.20:8188',
                              DetectedBackend('', 'Nothing answered at http://192.168.1.20:8188.')))
    return window


def _generator_setup_install(controller: 'AppController', app_config: 'AppConfig', cache: 'Cache',
                             phase: str) -> QWidget:
    """Returns the generator window during an install of ComfyUI with a fake engine: on the plan page (`phase`
    'plan'), on the plan or add page of a computer without enough memory ('plan_low_memory', 'add_low_memory'), or on a pending entry's page while it installs ('running'), after it failed ('failed') or after it
    stopped ('stopped')."""
    # pylint: disable=import-outside-toplevel,protected-access
    from pathlib import Path
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
    from intrapaint.controller.image_generation.backend_install.backend_installer import InstallOutcome, \
        InstallResult
    from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstallProgress, \
        InstallStepId
    from intrapaint.controller.image_generation.backend_install.install_manifest import load_install_manifest
    from intrapaint.controller.image_generation.backend_install.managed_comfyui import PendingInstall, \
        new_install_dict
    from intrapaint.controller.image_generation.hardware_fit import FitLevel, FitReason
    from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
    from test.controller.image_generation.backend_install.fake_install_engine import NVIDIA_PROFILE, \
        FakeInstallEngine, fake_fit
    generators = controller._generators.generators
    engine = FakeInstallEngine()
    manifest = load_install_manifest()
    if phase.endswith('_low_memory'):
        engine.fit = fake_fit(FitLevel.NOT_ENOUGH_MEMORY, FitReason.LOW_RAM)
    root = Path('/home/user/.local/share/IntraPaint/backends')
    app_config.set(AppConfig.BACKEND_INSTALL_DIR, str(root))
    entry = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8188')
    entry.name = 'ComfyUI'
    entry.install = new_install_dict(PendingInstall(engine.engine_id, root / 'comfyui', Accelerator.NVIDIA), 8188)
    cache.set(Cache.BACKENDS, [] if phase.startswith(('plan', 'add')) else [entry.to_json()])
    window = GeneratorSetupWindow(cache, [generators.sd_webui, generators.sd_comfyui], [generators.glid_web], [],
                                  lambda _work, _done: None, app_config, [engine], manifest.models, manifest.model_bases)
    window.mark_active_generator(generators.null)
    window.add_page()._apply_machine((NVIDIA_PROFILE, [engine], engine.plan(NVIDIA_PROFILE, root)))
    if phase == 'add_low_memory':
        window.show_add_page()
        return window
    if phase.startswith('plan'):
        window.show_plan_page()
        return window
    window.select_row(entry.id)
    if phase == 'stopped':
        return window
    window.show_install_started(entry.id)
    for line in ('Resolved 31 packages in 1.42s', 'Downloading torch (2.4GiB)'):
        window.show_install_progress(entry.id, InstallProgress(InstallStepId.INSTALL_COMFYUI, None, line))
    if phase == 'failed':
        window.show_install_finished(entry.id, InstallOutcome(
            InstallResult.FAILED, step=InstallStepId.INSTALL_COMFYUI,
            message='install_comfyui failed: python exited with code 1'))
    return window


def _filter_modal(controller: 'AppController', key_config: 'KeyConfig', filter_name: str) -> QWidget:
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.key_config import KeyConfig
    from intrapaint.image.filter.blur import BlurFilter
    from intrapaint.image.filter.rgb_color_balance import RGBColorBalanceFilter
    from intrapaint.image.filter.invert import InvertFilter
    _with_sample_image(controller)
    filter_class = {'blur': BlurFilter, 'rgb_color_balance': RGBColorBalanceFilter, 'invert': InvertFilter}[filter_name]
    return filter_class(controller._image_stack).get_filter_modal(controller._app_state, key_config)


def _resize_canvas(controller: 'AppController', app_config: 'AppConfig', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.ui.modal.resize_canvas_modal import ResizeCanvasModal
    _with_sample_image(controller)
    return ResizeCanvasModal(controller._image_stack, app_config, cache)


@contextmanager
def _sd_upscaling_cache(cache: 'Cache') -> Iterator[None]:
    """Sets the Cache values a WebUI backend with ControlNet tile upscaling leaves, and restores them afterwards."""
    # pylint: disable=import-outside-toplevel
    from sd_backend_client import CONTROLNET_MODEL_NONE, ControlNetModel, ControlNetPreprocessor, ControlNetUnit, \
        PreprocessorParams
    from intrapaint.config.cache import Cache
    from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import SavedControlNetUnit
    tile_model = 'control_v11f1e_sd15_tile'
    preprocessor = ControlNetPreprocessor(name='tile_resample')
    tile_unit = ControlNetUnit(model=ControlNetModel(tile_model),
                               preprocessor=PreprocessorParams(typedef=preprocessor, parameter_values={}),
                               control_strength=0.75, control_start=0.1, control_end=0.9)
    values = {Cache.SD_UPSCALING_AVAILABLE: True, Cache.USE_STABLE_DIFFUSION_UPSCALING: True,
              Cache.ULTIMATE_UPSCALE_SCRIPT_AVAILABLE: True,
              Cache.GENERATOR_SCALING_MODES: ['ESRGAN_4x', 'R-ESRGAN 4x+', 'SwinIR_4x'],
              Cache.SD_UPSCALING_CONTROLNET_TILE_MODELS: [tile_model, CONTROLNET_MODEL_NONE],
              Cache.SD_UPSCALING_CONTROLNET_TILE_PREPROCESSORS: [preprocessor.model_dump_json()],
              Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS: SavedControlNetUnit(True, '', tile_unit).to_json()}
    saved = {key: cache.get(key) for key in values}
    with ExitStack() as stack:
        for key, value in values.items():
            cache.set(key, value)
            stack.callback(cache.set, key, saved[key])
        yield


def _image_scale(controller: 'AppController', app_config: 'AppConfig', cache: 'Cache',
                 multi_layer: bool) -> QWidget:
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.ui.modal.image_scale_modal import ImageScaleModal
    size = controller._image_stack.size
    return ImageScaleModal(size.width(), size.height(), app_config, cache, multi_layer)


def _lora_window(_controller: 'AppController', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache
    from intrapaint.ui.window.extra_network_window import ExtraNetworkWindow
    names = ('add_detail', 'lcm_lora_sdxl', 'watercolor_style_v2', 'film_grain', 'detail_tweaker_xl')
    loras = [{'name': name, 'alias': name, 'path': f'/models/Lora/{name}.safetensors', 'metadata': '{}'}
             for name in names]
    images: dict[str, Optional[QImage]] = {names[0]: _sample_image(QSize(150, 150)),
                                           names[2]: _sample_image(QSize(150, 100))}
    return ExtraNetworkWindow(loras, images, cache)


@contextmanager
def _prompt_styles_cache(cache: 'Cache') -> Iterator[None]:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache
    styles = [{'name': 'Cinematic', 'prompt': '{prompt}, cinematic lighting, shallow depth of field, film grain',
               'negative_prompt': 'cartoon, flat colors'},
              {'name': 'Watercolor', 'prompt': 'watercolor painting, soft edges, paper texture',
               'negative_prompt': 'photo, sharp'},
              {'name': 'Line art', 'prompt': 'clean line art, monochrome', 'negative_prompt': 'shading, color'}]
    saved = cache.get(Cache.STYLES)
    cache.set(Cache.STYLES, [json.dumps(style) for style in styles])
    try:
        yield
    finally:
        cache.set(Cache.STYLES, saved)


def _prompt_styles(_controller: 'AppController', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel,protected-access
    from intrapaint.config.cache import Cache
    from intrapaint.ui.window.prompt_style_window import PromptStyleWindow
    window = PromptStyleWindow(cache, save_enabled=True)
    window._style_list.setCurrentRow(0)
    return window


def _metadata_window(_controller: 'AppController', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache
    from intrapaint.image.image_metadata import ImageMetadata
    from intrapaint.ui.window.metadata_window import MetadataWindow
    parameters = ('a lighthouse at dusk\nNegative prompt: blurry\n'
                  'Steps: 25, Sampler: Euler a, CFG scale: 7, Seed: 1234, Size: 512x512, Model: sample_model, '
                  'Lora hashes: "add_detail: 7c6bad76eb54"')
    metadata = ImageMetadata({'parameters': parameters})
    return MetadataWindow(metadata, cache, lambda: 'sample.png')


def _login(_controller: 'AppController') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.ui.modal.login_modal import LoginModal
    return LoginModal(lambda _user, _password: None)


def _new_image(_controller: 'AppController', app_config: 'AppConfig', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.ui.modal.new_image_modal import NewImageModal
    return NewImageModal(512, 512, app_config, cache)


def _animation_save(_controller: 'AppController', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache
    from intrapaint.ui.modal.animation_save_modal import AnimationSaveModal
    return AnimationSaveModal(cache)


def _color_dialog(_controller: 'AppController', app_config: 'AppConfig', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.ui.modal.color_dialog import ColorDialog
    dialog = ColorDialog(app_config, cache)
    start = QColor('#3a7bd5')
    dialog.selected_color = QColor('#e07a3a')
    dialog.comparison.set_original(start)
    dialog.comparison.set_color(dialog.selected_color)
    return dialog


def _layout_name(_controller: 'AppController') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.ui.modal.layout_name_modal import LayoutNameModal
    return LayoutNameModal('Save layout', 'Layout 1')


@contextmanager
def _saved_layouts(cache: 'Cache') -> Iterator[None]:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache
    from intrapaint.ui.dock import saved_layouts
    names = ('Inpainting', 'Painting', 'Wide monitor')
    existing = set(saved_layouts.layout_names(cache))
    for name in names:
        if name not in existing:
            saved_layouts.save_layout(cache, name, '')
    try:
        yield
    finally:
        for name in names:
            if name not in existing:
                saved_layouts.delete_layout(cache, name)


def _manage_layouts(_controller: 'AppController', cache: 'Cache') -> QWidget:
    # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache
    from intrapaint.ui.modal.manage_layouts_modal import ManageLayoutsModal
    return ManageLayoutsModal(lambda _name: None, cache)


def window_scenes(controller: 'AppController', app_config: 'AppConfig', cache: 'Cache',
                  key_config: 'KeyConfig') -> list[WindowScene]:
    """Returns every secondary window scene for a mock-mode AppController and the configs it was built with, in
    capture order."""
    return [
        WindowScene('message_error', _error_box),
        WindowScene('message_warning_reminder', lambda c: _warning_box(c, app_config)),
        WindowScene('message_confirm', _confirm_box),
        WindowScene('message_confirm_remember', lambda c: _confirm_remember_box(c, app_config)),
        WindowScene('message_confirm_discard', _discard_box),
        WindowScene('message_bug_report', _bug_report_box),
        WindowScene('new_image', lambda c: _new_image(c, app_config, cache)),
        WindowScene('resize_canvas', lambda c: _resize_canvas(c, app_config, cache), resizable=True),
        WindowScene('image_scale_basic', lambda c: _image_scale(c, app_config, cache, False)),
        WindowScene('image_scale_sd_upscaling', lambda c: _image_scale(c, app_config, cache, True),
                    context=lambda: _sd_upscaling_cache(cache)),
        WindowScene('animation_save', lambda c: _animation_save(c, cache)),
        WindowScene('filter_blur', lambda c: _filter_modal(c, key_config, 'blur'), resizable=True),
        WindowScene('filter_rgb_color_balance', lambda c: _filter_modal(c, key_config, 'rgb_color_balance'),
                    resizable=True),
        WindowScene('filter_invert', lambda c: _filter_modal(c, key_config, 'invert'), resizable=True),
        WindowScene('color_dialog', lambda c: _color_dialog(c, app_config, cache), resizable=True),
        WindowScene('layout_name', _layout_name),
        WindowScene('manage_layouts', lambda c: _manage_layouts(c, cache), context=lambda: _saved_layouts(cache)),
        WindowScene('generator_setup', lambda c: _generator_setup(c, cache), resizable=True),
        WindowScene('generator_setup_login', lambda c: _generator_setup_login(c, cache), resizable=True),
        WindowScene('generator_setup_launch', lambda c: _generator_setup_launch(c, cache), resizable=True),
        WindowScene('generator_setup_empty', lambda c: _generator_setup_empty(c, cache), resizable=True),
        *[WindowScene(f'generator_setup_install_{phase}',
                      lambda c, p=phase: _generator_setup_install(c, app_config, cache, p), resizable=True)
          for phase in ('plan', 'plan_low_memory', 'add_low_memory', 'running', 'failed', 'stopped')],
        WindowScene('lora_models', lambda c: _lora_window(c, cache), resizable=True, full_content=True),
        WindowScene('prompt_styles', lambda c: _prompt_styles(c, cache), resizable=True,
                    context=lambda: _prompt_styles_cache(cache)),
        WindowScene('metadata', lambda c: _metadata_window(c, cache), lambda window: window.size(), resizable=True),
        WindowScene('login', _login),
        *_settings_scenes(controller, app_config, key_config),
    ]

