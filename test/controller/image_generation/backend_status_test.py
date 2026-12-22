"""Tests the status checks and kind detection in `backend_status`, against canned HTTP responses."""
from typing import Any, Callable
from unittest.mock import patch

import requests
from sd_backend_client import A1111Webservice, AuthError

from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus, check_login, \
    detect_backend, probe_backend
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.fake_sd_backend import FakeResponse, FakeSdBackend

COMFYUI_STATS = {'system': {'os': 'posix'}, 'devices': []}
WEBUI_OPTIONS = {'sd_model_checkpoint': 'model.safetensors'}


def _serve(routes: dict[str, FakeResponse | Exception]) -> Callable[..., Any]:
    """Returns a `requests.Session.get` replacement that answers by path, and refuses unknown paths."""

    def _get(_session, address: str, **_kwargs) -> FakeResponse:
        path = '/' + address.split('://', 1)[-1].split('/', 1)[-1]
        response = routes.get(path, requests.exceptions.ConnectionError('refused'))
        if isinstance(response, Exception):
            raise response
        return response
    return _get


class BackendStatusTest(IntraPaintTestCase):
    """Checks servers with `requests.Session.get` patched, so the client's own auth handling runs."""

    def setUp(self) -> None:
        super().setUp()
        login_patch = patch('intrapaint.controller.image_generation.sd_adapters.credentials_adapter.LoginModal',
                            side_effect=AssertionError('A status check opened the login prompt'))
        login_patch.start()
        self.addCleanup(login_patch.stop)

    def _probe(self, kind: str, routes: dict[str, FakeResponse | Exception]) -> BackendStatus:
        with patch.object(requests.Session, 'get', _serve(routes)):
            return probe_backend(kind, 'http://box:1234')

    def test_reachable(self) -> None:
        """A server answering its kind's check is reachable."""
        self.assertEqual(self._probe(KIND_COMFYUI, {'/system_stats': FakeResponse(COMFYUI_STATS)}).state,
                         BackendState.REACHABLE)
        self.assertEqual(self._probe(KIND_WEBUI, {'/sdapi/v1/options': FakeResponse(WEBUI_OPTIONS)}).state,
                         BackendState.REACHABLE)

    def test_login_required_never_prompts(self) -> None:
        """A 401 reports that a login is required, and never opens the login prompt."""
        for kind, path in ((KIND_COMFYUI, '/system_stats'), (KIND_WEBUI, '/sdapi/v1/options')):
            with self.subTest(kind=kind):
                status = self._probe(kind, {path: FakeResponse({'detail': 'Not authenticated'}, status_code=401)})
                self.assertEqual(status.state, BackendState.LOGIN_REQUIRED)

    def test_check_login(self) -> None:
        """A login counts as accepted when an API request with it succeeds, whatever the login endpoint answers."""
        cases = ((404, 200, BackendState.REACHABLE, ''),
                 (200, 200, BackendState.REACHABLE, ''),
                 (200, 401, BackendState.LOGIN_REQUIRED, 'accept that username and password'),
                 (200, 500, BackendState.UNREACHABLE, '500'))
        for login_code, options_code, state, reason in cases:
            with self.subTest(login=login_code, options=options_code), FakeSdBackend() as backend, \
                    patch.object(A1111Webservice, 'set_auth', autospec=True) as set_auth:
                backend.route('POST', A1111Webservice.Endpoints.LOGIN, FakeResponse({}, status_code=login_code))
                backend.route('GET', A1111Webservice.Endpoints.OPTIONS,
                              FakeResponse(WEBUI_OPTIONS, status_code=options_code))
                status = check_login('http://box:1234', 'user', 'secret')
                self.assertEqual(status.state, state)
                self.assertIn(reason, status.reason)
                self.assertEqual(set_auth.call_args.args[1], ('user', 'secret'))
                self.assertEqual(backend.posts()[0].arguments['body'], {'username': 'user', 'password': 'secret'})

    def test_unreachable_reasons(self) -> None:
        """Each way a check fails is unreachable, with a reason naming the server."""
        cases = {'nothing answers': (KIND_COMFYUI, {}, 'Nothing answered'),
                 'timeout': (KIND_COMFYUI, {'/system_stats': requests.exceptions.Timeout()}, 'too long'),
                 'webui without --api': (KIND_WEBUI, {'/sdapi/v1/options': FakeResponse({}, status_code=404)},
                                         '--api'),
                 'wrong kind': (KIND_COMFYUI, {'/system_stats': FakeResponse({'other': 1})}, 'not as ComfyUI')}
        for name, (kind, routes, reason) in cases.items():
            with self.subTest(case=name):
                status = self._probe(kind, routes)
                self.assertEqual(status.state, BackendState.UNREACHABLE)
                self.assertIn(reason, status.reason)
                self.assertIn('box:1234', status.reason)

    def test_detect_kind(self) -> None:
        """Detection labels a server by the first check it answers, ComfyUI first."""
        routes: dict[str, FakeResponse | Exception] = {'/system_stats': FakeResponse(COMFYUI_STATS),
                                                       '/sdapi/v1/options': FakeResponse(WEBUI_OPTIONS)}
        with patch.object(requests.Session, 'get', _serve(routes)):
            self.assertEqual(detect_backend('http://box:1234').kind, KIND_COMFYUI)
        routes['/system_stats'] = FakeResponse({'detail': 'Not Found'}, status_code=404)
        with patch.object(requests.Session, 'get', _serve(routes)):
            self.assertEqual(detect_backend('http://box:1234').kind, KIND_WEBUI)

    def test_detect_webui_needing_login(self) -> None:
        """A server that asks for a login is a WebUI, since only WebUI does."""
        with patch('intrapaint.controller.image_generation.backend_status.connect_to_backend',
                   side_effect=AuthError('login required')):
            self.assertEqual(detect_backend('http://box:1234').kind, KIND_WEBUI)

    def test_detect_failure_reasons(self) -> None:
        """Detection that finds no server gives no kind and says why."""
        with patch.object(requests.Session, 'get', _serve({})):
            detected = detect_backend('http://box:1234')
        self.assertEqual(detected.kind, '')
        self.assertIn('Nothing answered', detected.reason)
        with patch.object(requests.Session, 'get', _serve({'/system_stats': FakeResponse({}, status_code=404),
                                                           '/sdapi/v1/options': FakeResponse({}, status_code=404)})):
            detected = detect_backend('http://box:1234')
        self.assertEqual(detected.kind, '')
        self.assertIn('not as a ComfyUI or WebUI server', detected.reason)
        self.assertEqual(detect_backend('  ').kind, '')
