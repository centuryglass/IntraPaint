"""Checks whether a Stable Diffusion server answers, and which kind it is, without ever asking for a login.

The backend window's status polling and its "Connect to a server" card use these checks. They build their own
short-lived clients with no credentials provider, so a server that wants a login reports `LOGIN_REQUIRED` and never
opens `LoginModal`. `check_login` checks a login the user already entered. Each call blocks on the
network, so callers run it off the main thread.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

import requests
from PySide6.QtWidgets import QApplication
from sd_backend_client import A1111Webservice, AuthError, BackendConnectionError, BackendTimeoutError, \
    ComfyUiWebservice, SDBackendError, UnexpectedResponseError, connect_to_backend
from sd_backend_client.api.comfyui_webservice import ComfyEndpoints

from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI
from intrapaint.controller.image_generation.sd_adapters.credentials_adapter import apply_login

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.image_generation.backend_status'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


NO_ANSWER_REASON = _tr('Nothing answered at {url}.')
TIMEOUT_REASON = _tr('{url} took too long to answer.')
NOT_A_BACKEND_REASON = _tr('{url} answered, but not as a ComfyUI or WebUI server. A WebUI needs --api.')
WRONG_KIND_REASON = _tr('{url} answered with status {status}, not as {kind}.')
API_OFF_REASON = _tr('{url} answered, but its API is off. Start it with --api.')
LOGIN_REJECTED_REASON = _tr("The server didn't accept that username and password.")
NO_ADDRESS_REASON = _tr('Enter a server address.')

# Seconds a status check waits for each request. Short, so one silent server doesn't hold up a polling round:
PROBE_TIMEOUT = 3.0
# Seconds "Connect to a server" waits for each request:
DETECT_TIMEOUT = 10.0


class BackendState(Enum):
    """What a status check found."""
    REACHABLE = 'reachable'
    LOGIN_REQUIRED = 'login_required'
    UNREACHABLE = 'unreachable'


@dataclass(frozen=True)
class BackendStatus:
    """The result of one status check. `reason` explains an `UNREACHABLE` state, or the `LOGIN_REQUIRED` state of a
    rejected login, and is empty otherwise."""
    state: BackendState
    reason: str = ''


def _json_object(response: requests.Response) -> dict[str, Any]:
    """Returns a response's body if it is a successful JSON object, or an empty dict."""
    if response.status_code != 200:
        return {}
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _error_status(url: str, err: SDBackendError) -> BackendStatus:
    if isinstance(err, BackendTimeoutError):
        return BackendStatus(BackendState.UNREACHABLE, TIMEOUT_REASON.format(url=url))
    if isinstance(err, BackendConnectionError):
        return BackendStatus(BackendState.UNREACHABLE, NO_ANSWER_REASON.format(url=url))
    return BackendStatus(BackendState.UNREACHABLE, str(err))


def probe_backend(kind: str, url: str, timeout: float = PROBE_TIMEOUT) -> BackendStatus:
    """Returns whether the server at `url` answers as `kind` (`KIND_COMFYUI` or `KIND_WEBUI`).

    ComfyUI is checked with `/system_stats`, and WebUI with `/sdapi/v1/options`, which `--api` enables and
    `--api-auth` protects. A 401 from either is `LOGIN_REQUIRED`.
    """
    if kind == KIND_COMFYUI:
        webservice: ComfyUiWebservice | A1111Webservice = ComfyUiWebservice(url, timeout)
        endpoint = ComfyEndpoints.SYSTEM_STATS
        expected_key = 'system'
    else:
        assert kind == KIND_WEBUI, f'Unexpected backend kind {kind}'
        webservice = A1111Webservice(url, request_timeout=timeout)
        endpoint = A1111Webservice.Endpoints.OPTIONS
        expected_key = ''
    try:
        response = webservice.get(endpoint, fail_on_auth_error=True, throw_on_failure=False)
    except SDBackendError as err:
        return _error_status(url, err)
    finally:
        webservice.disconnect()
    if response.status_code == 401:
        return BackendStatus(BackendState.LOGIN_REQUIRED)
    body = _json_object(response)
    if body and (expected_key == '' or expected_key in body):
        return BackendStatus(BackendState.REACHABLE)
    if kind == KIND_WEBUI and response.status_code == 404:
        return BackendStatus(BackendState.UNREACHABLE, API_OFF_REASON.format(url=url))
    kind_name = 'ComfyUI' if kind == KIND_COMFYUI else 'WebUI'
    return BackendStatus(BackendState.UNREACHABLE, WRONG_KIND_REASON.format(url=url, status=response.status_code,
                                                                           kind=kind_name))


def check_login(url: str, username: str, password: str, timeout: float = DETECT_TIMEOUT) -> BackendStatus:
    """Returns whether the WebUI at `url` accepts a login: `REACHABLE` if so, or `LOGIN_REQUIRED` or `UNREACHABLE` with
    the reason."""
    webservice = A1111Webservice(url, request_timeout=timeout)
    try:
        apply_login(webservice, username, password)
        response = webservice.get(A1111Webservice.Endpoints.OPTIONS, fail_on_auth_error=True, throw_on_failure=False)
    except SDBackendError as err:
        return _error_status(url, err)
    finally:
        webservice.disconnect()
    if response.status_code == 401:
        return BackendStatus(BackendState.LOGIN_REQUIRED, LOGIN_REJECTED_REASON)
    if response.status_code != 200:
        return BackendStatus(BackendState.UNREACHABLE,
                             WRONG_KIND_REASON.format(url=url, status=response.status_code, kind='WebUI'))
    return BackendStatus(BackendState.REACHABLE)


@dataclass(frozen=True)
class DetectedBackend:
    """The result of `detect_backend`: the server's kind, or '' with the reason none was found."""
    kind: str
    reason: str = ''


def detect_backend(url: str, timeout: float = DETECT_TIMEOUT) -> DetectedBackend:
    """Returns which kind of server answers at `url`, trying ComfyUI first, then WebUI.

    A WebUI that answers 401 counts as a WebUI, since only WebUI asks for a login.
    """
    url = url.strip()
    if url == '':
        return DetectedBackend('', NO_ADDRESS_REASON)
    try:
        client = connect_to_backend(url, request_timeout=timeout)
    except AuthError:
        return DetectedBackend(KIND_WEBUI)
    except UnexpectedResponseError:
        return DetectedBackend('', NOT_A_BACKEND_REASON.format(url=url))
    except SDBackendError as err:
        return DetectedBackend('', _error_status(url, err).reason)
    kind = KIND_COMFYUI if isinstance(client, ComfyUiWebservice) else KIND_WEBUI
    client.disconnect()
    return DetectedBackend(kind)
