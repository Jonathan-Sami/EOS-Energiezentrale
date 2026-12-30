"""The price import of EOS is written only when it changed, and only confirmed."""
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

from custom_components.eos_energiezentrale.energy.adapters.eos_api import EOS
from custom_components.eos_energiezentrale.energy.sdk.failures import BackendError

REQUEST = 'custom_components.eos_energiezentrale.energy.adapters.eos_api.request'


class Backend:
    def __init__(self, keep=False):
        self.stored = None
        self.calls = []
        self.keep = keep  # simulate EOS not keeping the write

    def request(self, url, method='GET', payload=None, **_):
        path = urlsplit(url).path
        self.calls.append((method, path))
        if path == '/v1/config' and method == 'GET':
            return {'elecprice': {'elecpriceimport': {'import_json': self.stored}}}
        if path == '/v1/config' and method == 'PUT':
            if not self.keep:
                self.stored = payload['elecprice']['elecpriceimport']['import_json']
            return {}
        if path == '/v1/config/file' and method == 'PUT':
            return {}
        raise AssertionError(path)


def test_a_new_series_is_written_confirmed_and_saved():
    backend = Backend()
    with patch(REQUEST, side_effect=backend.request):
        assert EOS('http://eos').set_price_import('{"a": 1}') is True
        assert EOS('http://eos').set_price_import('{"a": 1}') is False
    assert backend.calls == [('GET', '/v1/config'), ('PUT', '/v1/config'), ('GET', '/v1/config'),
                             ('PUT', '/v1/config/file'), ('GET', '/v1/config')]
    assert backend.stored == '{"a": 1}'


def test_a_write_eos_does_not_keep_is_reported_and_never_saved():
    backend = Backend(keep=True)
    with patch(REQUEST, side_effect=backend.request), pytest.raises(BackendError) as failure:
        EOS('http://eos').set_price_import('{"a": 1}')
    assert failure.value.reason == 'price_import_unconfirmed'
    assert ('PUT', '/v1/config/file') not in backend.calls
