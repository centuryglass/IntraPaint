"""Builds a `FakeSdBackend` that both Stable Diffusion generators can connect to, for tests of the whole application."""
from typing import Any

from sd_backend_client import A1111Webservice
from sd_backend_client.api.comfyui_webservice import ComfyEndpoints, ComfyModelType

from test.controller.image_generation.fake_sd_backend import FakeResponse, FakeSdBackend
from test.controller.image_generation.sd_comfyui_generator_backend_test import KSAMPLER_INFO
from test.controller.image_generation.sd_webui_generator_test import webui_image_response

LCM_SAMPLER_NAME = 'LCM'
LCM_LORA_NAME = 'lcm-lora-sdv1-5'
_A1111 = A1111Webservice.Endpoints
_MISSING = FakeResponse({'detail': 'Not Found'}, status_code=404)


def _webui_lora(name: str) -> dict[str, str]:
    return {'name': name, 'alias': name, 'path': f'/models/Lora/{name}.safetensors'}


def connected_backend() -> FakeSdBackend:
    """Returns a backend with the routes both generators request while connecting, an LCM sampler and LoRA, and WebUI
    prompt styles. WebUI generation succeeds and ComfyUI generation fails. `set_loras` changes what a later refresh
    finds."""
    backend = FakeSdBackend()
    options: dict[str, Any] = {'sd_model_checkpoint': 'model.safetensors', 'CLIP_stop_at_last_layers': 1}
    routes: dict[str, Any] = {
        '/login_check': {},
        _A1111.OPTIONS: lambda _args: dict(options),
        _A1111.SD_MODELS: [{'title': 'model.safetensors', 'model_name': 'model', 'filename': '/m/model.safetensors'}],
        _A1111.VAE_MODELS: [],
        _A1111.SAMPLERS: [{'name': name, 'aliases': [], 'options': {}} for name in ('Euler a', LCM_SAMPLER_NAME)],
        _A1111.UPSCALERS: [],
        _A1111.SCRIPTS: {'txt2img': [], 'img2img': []},
        _A1111.EXTRA_NW_THUMB: _MISSING,
        _A1111.STYLES: [{'name': 'cinematic', 'prompt': 'cinematic {prompt}', 'negative_prompt': ''}],
        _A1111.CONTROLNET_MODELS: {'model_list': []},
        _A1111.CONTROLNET_MODULES: {'module_list': []},
        _A1111.CONTROLNET_CONTROL_TYPES: _MISSING,
        _A1111.SCHEDULERS: [],
        _A1111.INTERROGATE: _MISSING,
        _A1111.PROGRESS: {'progress': 0.0, 'eta_relative': 0.0, 'current_image': None, 'textinfo': None, 'state': {}},
        ComfyEndpoints.SYSTEM_STATS: {
            'system': {'os': 'linux', 'ram_total': 0, 'ram_free': 0, 'comfyui_version': '0.3.0',
                       'python_version': '3.12', 'pytorch_version': '2.5', 'embedded_python': False, 'argv': []},
            'devices': []},
        ComfyEndpoints.OBJECT_INFO: {},
        f'{ComfyEndpoints.OBJECT_INFO}/': {},
        f'{ComfyEndpoints.OBJECT_INFO}/KSampler': {'KSampler': {**KSAMPLER_INFO['KSampler'], 'input': {'required': {
            'sampler_name': [['euler', LCM_SAMPLER_NAME.lower()]], 'scheduler': [['normal', 'karras']]}}}},
        f'{ComfyEndpoints.MODELS}/': [],
        f'{ComfyEndpoints.MODELS}/{ComfyModelType.CHECKPOINT.value}': ['model.safetensors'],
    }
    for endpoint, response in routes.items():
        backend.route('GET', endpoint, response)
    for endpoint, response in ((_A1111.OPTIONS, {}), (_A1111.REFRESH_CKPT, {}), (_A1111.REFRESH_LORA, {}),
                               (_A1111.REFRESH_VAE, {}), (_A1111.TXT2IMG, webui_image_response),
                               (_A1111.IMG2IMG, webui_image_response), (ComfyEndpoints.FREE, {}),
                               (ComfyEndpoints.PROMPT, FakeResponse({'error': 'Out of memory'}, status_code=500))):
        backend.route('POST', endpoint, response)
    set_loras(backend, [LCM_LORA_NAME])
    return backend


def set_loras(backend: FakeSdBackend, names: list[str]) -> None:
    """Changes which LoRA models the backend has."""
    backend.route('GET', _A1111.LORA_MODELS, [_webui_lora(name) for name in names])
    backend.route('GET', f'{ComfyEndpoints.MODELS}/{ComfyModelType.LORA.value}',
                  [f'{name}.safetensors' for name in names])
