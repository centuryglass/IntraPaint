"""Generate images using GLID-3-XL running locally."""
import logging
import os
from argparse import Namespace
from typing import Optional, Any

from PySide6.QtCore import QSize, SignalInstance
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.modal.settings_modal import SettingsModal
from intrapaint.ui.panel.generators.glid_panel import GlidPanel
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker
from intrapaint.util.optional_import import optional_import, check_import
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from intrapaint.util.validation import assert_types
from intrapaint.util.visual.pil_image_utils import pil_image_to_qimage, qimage_to_pil_image

# Imports require considerable setup and many extra nested dependencies, so all of them are imported as optional to
# prevent crashing when GLID-3-XL isn't fully configured.
torch = optional_import('torch')
get_device = optional_import('glid_3_xl.ml_utils', attr_name='get_device')
foreach_image_in_sample = optional_import('glid_3_xl.ml_utils', attr_name='foreach_image_in_sample')
create_sample_function = optional_import('glid_3_xl.create_sample_function',
                                         attr_name='create_sample_function')
load_models = optional_import('glid_3_xl.load_models', attr_name='load_models')
generate_samples = optional_import('glid_3_xl.generate_samples', attr_name='generate_samples')

logger = logging.getLogger(__name__)

# The QCoreApplication.translate context for strings in this file
TR_ID = 'controller.image_generation.glid3_xl_generator'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


DEFAULT_GLID_MODEL = 'models/inpaint.pt'
MIN_GLID_VRAM = 8000000000  # This is just a rough estimate.
GLID_CONFIG_CATEGORY = QApplication.translate('config.application_config', 'GLID-3-XL')
GLID_GENERATOR_NAME = _tr('GLID-3-XL image generation')
GLID_GENERATOR_DESCRIPTION = _tr('The legacy GLID-3-XL inpainting model, run on this computer.')


MISSING_DEPS_ERROR = _tr('Required dependencies are missing: <code>{dependency_list}</code>')
NOT_ENOUGH_VRAM_ERROR = _tr('Not enough VRAM for the GLID-3-XL generator: {mem_free} free memory found, expected at'
                            ' least {min_vram}')
MISSING_MODEL_ERROR = _tr('{model_name} model file expected at "{model_path}" is missing')

EXPECTED_MODULE_NAMES = ['torch', 'torchvision', 'pytorch-lightning', 'transformers', 'PyYAML', 'tqdm', 'scipy',
                         'regex', 'numpy', 'blobfile', 'einops', 'openai-clip', 'setuptools']
MISSING_REPO_ERROR = _tr('Missing required {repo_name} repository, please run `git clone {repo_url}` within the '
                         'IntraPaint directory.')
TAMING_TRANSFORMERS_REPO = 'https://github.com/CompVis/taming-transformers.git'
LATENT_DIFFUSION_REPO = 'https://github.com/CompVis/latent-diffusion.git'


GLID_MODEL = 'GLID-3-XL'
BERT_MODEL = 'BERT'
KL_MODEL = 'KL'


class Glid3XLGenerator(ImageGenerator):
    """Interface for providing image generation capabilities."""

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, cache: Cache,
                 app_config: AppConfig, key_config: KeyConfig, args: Namespace) -> None:
        super().__init__(window, image_stack, app_state, cache, app_config, key_config)
        config = self._app_config()
        self._control_panel: Optional[GlidPanel] = None
        self._clip_guidance = args.clip_guidance
        self._ddim = args.ddim
        self._ddpm = args.ddpm
        self._model_path = config.get(AppConfig.GLID_MODEL_PATH)
        self._bert_path = config.get(AppConfig.BERT_MODEL_PATH)
        self._kl_path = config.get(AppConfig.GLID_VAE_MODEL_PATH)
        self._clip_model_name = config.get(AppConfig.CLIP_MODEL_NAME)
        self._steps = args.steps
        self._clip_guidance = args.clip_guidance
        self._cpu = args.cpu
        self._ddpm = args.ddpm
        self._ddim = args.ddim

        if args.model_path is not None:
            self._model_path = args.model_path
        if args.bert_path is not None:
            self._bert_path = args.bert_path
        if args.kl_path is not None:
            self._kl_path = args.kl_path
        if args.clip_model is not None:
            self._clip_model_name = args.clip_model

        self._model_params: Optional[dict[str, Any]] = None
        self._model: Optional[Any] = None
        self._diffusion: Optional[Any] = None
        self._ldm: Optional[Any] = None
        self._bert: Optional[Any] = None
        self._clip_model: Optional[Any] = None
        self._clip_preprocess: Optional[Any] = None
        self._normalize: Optional[Any] = None

    def get_display_name(self) -> str:
        """Returns a display name identifying the generator."""
        return GLID_GENERATOR_NAME

    def get_description(self) -> str:
        """Returns a one-line description of this generator."""
        return GLID_GENERATOR_DESCRIPTION

    def is_available(self) -> bool:
        """Returns whether the generator is supported on the current system."""
        for import_name, repo_name, repo_url in (('taming', 'taming-transformers', TAMING_TRANSFORMERS_REPO),
                                                 ('ldm', 'latent-diffusion', LATENT_DIFFUSION_REPO)):
            if not check_import(import_name):
                self.status_signal.emit(MISSING_REPO_ERROR.format(repo_name=repo_name, repo_url=repo_url))
                return False
        if None in (torch, get_device, foreach_image_in_sample, generate_samples, create_sample_function, load_models):
            missing_modules = ', '.join([module for module in EXPECTED_MODULE_NAMES if check_import(module) is False])
            self.status_signal.emit(MISSING_DEPS_ERROR.format(dependency_list=missing_modules))
            return False
        device = get_device()
        (mem_free, _) = torch.cuda.mem_get_info(device)
        if mem_free < MIN_GLID_VRAM:
            self.status_signal.emit(NOT_ENOUGH_VRAM_ERROR.format(mem_free=mem_free, min_vram=MIN_GLID_VRAM))
            return False
        for model_name, model_path in ((GLID_MODEL, self._model_path), (BERT_MODEL, self._bert_path),
                                       (KL_MODEL, self._kl_path)):
            if not os.path.exists(model_path):
                self.status_signal.emit(MISSING_MODEL_ERROR.format(model_name=model_name, model_path=model_path))
                return False
        return True

    def configure_or_connect(self) -> bool:
        """Handles any required steps necessary to configure the generator, install required components, and/or
           connect to required external services, returning whether the process completed correctly."""
        if not self.is_available():
            return False
        self._cache().set(Cache.GENERATION_SIZE, QSize(256, 256))
        self._cache().set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        device = get_device()
        logger.info('Using device: %s', device)
        self._model_params, self._model, self._diffusion, self._ldm, self._bert, self._clip_model, \
            self._clip_preprocess, self._normalize = load_models(device,
                                                                 model_path=self._model_path,
                                                                 bert_path=self._bert_path,
                                                                 kl_path=self._kl_path,
                                                                 clip_model_name=self._clip_model_name,
                                                                 steps=self._steps,
                                                                 clip_guidance=self._clip_guidance,
                                                                 cpu=self._cpu,
                                                                 ddpm=self._ddpm,
                                                                 ddim=self._ddim)
        return True

    def disconnect_or_disable(self) -> None:
        """Unload GLID-3-XL models."""
        assert torch is not None
        self._model_params = None
        self._model = None
        self._diffusion = None
        self._ldm = None
        self._bert = None
        self._clip_model = None
        self._clip_preprocess = None
        self._normalize = None
        torch.cuda.empty_cache()

    def init_settings(self, settings_modal: SettingsModal) -> None:
        """Updates a settings modal to add settings relevant to this generator."""
        settings_modal.load_from_config(self._app_config(), [GLID_CONFIG_CATEGORY])

    def refresh_settings(self, settings_modal: SettingsModal) -> None:
        """Reloads current values for this generator's settings, and updates them in the settings modal."""
        config = self._app_config()
        settings = {}
        for key in config.get_category_keys(GLID_CONFIG_CATEGORY):
            settings[key] = config.get(key)
        settings_modal.update_settings(settings)

    def update_settings(self, changed_settings: dict[str, Any]) -> None:
        """Applies any changed settings from a SettingsModal that are relevant to the image generator and require
           special handling."""
        config = self._app_config()
        glid_keys = config.get_category_keys(GLID_CONFIG_CATEGORY)
        for key, value in changed_settings.items():
            if key in glid_keys:
                config.set(key, value)

    def unload_settings(self, settings_modal: SettingsModal) -> None:
        """Unloads this generator's settings from the settings modal."""
        settings_modal.remove_category(self._app_config(), GLID_CONFIG_CATEGORY)

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a widget with inputs for controlling this generator."""
        if self._control_panel is None:
            self._control_panel = GlidPanel(self._app_state, self._cache(), self._app_config())
            self._control_panel.generate_signal.connect(self.start_and_manage_image_generation)
        return self._control_panel

    def generate(self,
                 status_signal: SignalInstance,
                 source_image: QImage,
                 mask_image: Optional[QImage] = None) -> None:
        """Generates new images. Image size, image count, prompts, etc. are loaded from AppConfig as needed.

        Parameters
        ----------
        status_signal : SignalInstance[str]
            Signal to emit when status updates are available.
        source_image : QImage
            Image used as a basis for the edited image.
        mask_image : QImage, optional
            Mask marking edited image region.
        """
        try:
            assert_types((source_image, mask_image), QImage)
        except TypeError as err:
            raise RuntimeError('GLID-3-XL inpainting always requires a source and mask image') from err
        cache = self._cache()
        assert source_image is not None
        assert mask_image is not None
        if source_image.size() != mask_image.size():
            raise RuntimeError(f'Selection and mask widths should match, found {source_image.size()}'
                               f' and {mask_image.size()}')
        if source_image.hasAlphaChannel():
            source_image = source_image.convertToFormat(QImage.Format.Format_RGB32)

        batch_size = self._cache().get(Cache.BATCH_SIZE)
        batch_count = self._cache().get(Cache.BATCH_COUNT)
        device = get_device()
        sample_fn, unused_clip_score_fn = create_sample_function(
            device,
            self._model,
            self._model_params,
            self._bert,
            self._clip_model,
            self._clip_preprocess,
            self._ldm,
            self._diffusion,
            self._normalize,
            image=None,  # Inpainting uses edit instead of this param
            mask=qimage_to_pil_image(mask_image),
            prompt=cache.get(Cache.PROMPT),
            negative=cache.get(Cache.NEGATIVE_PROMPT),
            guidance_scale=cache.get(Cache.GUIDANCE_SCALE),
            batch_size=batch_size,
            edit=qimage_to_pil_image(source_image),
            width=source_image.width(),
            height=source_image.height(),
            edit_width=source_image.width(),
            edit_height=source_image.height(),
            cutn=cache.get(Cache.CUTN),
            clip_guidance=self._clip_guidance,
            skip_timesteps=cache.get(Cache.SKIP_STEPS),
            ddpm=self._ddpm,
            ddim=self._ddim)

        # noinspection PyUnusedLocal
        def save_sample(i, sample, unused_clip_score=False) -> None:
            """Extract generated samples and repackage into the appropriate structure."""
            foreach_image_in_sample(
                sample,
                batch_size,
                self._ldm,
                lambda k, img: self._cache_generated_image(pil_image_to_qimage(img), (i * batch_size) + k))

        generate_samples(
            device,
            self._ldm,
            self._diffusion,
            sample_fn,
            save_sample,
            batch_size,
            batch_count,
            source_image.width,
            source_image.height)
