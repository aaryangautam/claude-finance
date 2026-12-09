import socket

import pytest
import urllib3

from finance import net
from finance.plaid_client import PlaidError, _TimeoutApiClient


def test_wait_for_dns_retries_until_resolved():
    calls = {"n": 0}

    def resolve(host, port):
        calls["n"] += 1
        if calls["n"] < 3:
            raise socket.gaierror("nodename nor servname provided")

    slept = []
    assert net.wait_for_dns("x", max_wait_s=60, every_s=15, resolve=resolve, sleep=slept.append) is True
    assert calls["n"] == 3 and slept == [15, 15]


def test_wait_for_dns_gives_up():
    def resolve(host, port):
        raise socket.gaierror("down")

    slept = []
    assert net.wait_for_dns("x", max_wait_s=30, every_s=15, resolve=resolve, sleep=slept.append) is False
    assert slept == [15, 15]


def test_plaid_requests_get_a_timeout_and_network_errors_become_plaid_errors(monkeypatch):
    import plaid

    seen = {}

    def fake_request(self, method, url, query_params=None, headers=None, post_params=None, body=None,
                     _preload_content=True, _request_timeout=None):
        seen["timeout"] = _request_timeout
        raise urllib3.exceptions.MaxRetryError(None, url, "Failed to resolve 'production.plaid.com'")

    monkeypatch.setattr(plaid.ApiClient, "request", fake_request)
    client = _TimeoutApiClient(plaid.Configuration(host=plaid.Environment.Sandbox))
    with pytest.raises(PlaidError) as ei:
        client.request("POST", "https://sandbox.plaid.com/transactions/sync")
    assert ei.value.code == "NETWORK"
    assert seen["timeout"] == (net.CONNECT_TIMEOUT_S, net.READ_TIMEOUT_S)
