import traceback

import pytest
import requests

from bandwidtharr.sabnzbd import SabnzbdClient


def test_call_redacts_api_key_on_connection_error(monkeypatch):
    client = SabnzbdClient("http://sab.example", api_key="supersecretkey123")

    def raise_connection_error(*args, **kwargs):
        raise requests.exceptions.ConnectionError(
            "Max retries exceeded with url: /sabnzbd/api?mode=queue&apikey=supersecretkey123&output=json"
        )

    monkeypatch.setattr(client.session, "get", raise_connection_error)

    with pytest.raises(RuntimeError) as exc_info:
        client._call({"mode": "queue"})

    assert "supersecretkey123" not in str(exc_info.value)
    assert "***" in str(exc_info.value)


def test_call_redacts_api_key_on_http_error(monkeypatch):
    client = SabnzbdClient("http://sab.example", api_key="supersecretkey123")

    class FakeResponse:
        def raise_for_status(self):
            raise requests.exceptions.HTTPError(
                "403 Client Error: Forbidden for url: "
                "http://sab.example/sabnzbd/api?mode=queue&apikey=supersecretkey123&output=json"
            )

    monkeypatch.setattr(client.session, "get", lambda *a, **k: FakeResponse())

    with pytest.raises(RuntimeError) as exc_info:
        client._call({"mode": "queue"})

    assert "supersecretkey123" not in str(exc_info.value)


def test_call_full_traceback_never_contains_the_key(monkeypatch):
    # A full traceback dump (if one were ever added later, e.g. log.exception())
    # walks the chained cause/context and re-stringifies the original
    # exception -- `from None` suppresses that chaining so a traceback of the
    # redacted RuntimeError can't reintroduce the unredacted key.
    client = SabnzbdClient("http://sab.example", api_key="supersecretkey123")

    def raise_connection_error(*args, **kwargs):
        raise requests.exceptions.ConnectionError("url has apikey=supersecretkey123 in it")

    monkeypatch.setattr(client.session, "get", raise_connection_error)

    try:
        client._call({"mode": "queue"})
        assert False, "expected RuntimeError"
    except RuntimeError as e:
        formatted = "".join(traceback.format_exception(type(e), e, e.__traceback__))

    assert "supersecretkey123" not in formatted


def test_speed_poll_captures_absolute_limit(monkeypatch):
    client = SabnzbdClient("http://sab.example", "test")
    queue = {"kbpersec": "2", "speedlimit_abs": "12345"}
    monkeypatch.setattr(client, "_call", lambda params: {"queue": queue})
    assert client.get_download_speed() == 2048
    assert client.download_limit == 12345


@pytest.mark.parametrize("result", [{"status": False, "error": "rejected"}, {}, None, {"status": "false"}])
def test_failed_speed_limit_is_not_acknowledged(monkeypatch, result):
    client = SabnzbdClient("http://sab.example", "test")
    monkeypatch.setattr(client, "_call", lambda params: result)
    with pytest.raises(RuntimeError, match="did not confirm"):
        client.set_download_limit(50000)


def test_confirmed_speed_limit_and_minimum_readback(monkeypatch):
    from bandwidtharr.main import limit_drifted

    client = SabnzbdClient("http://sab.example", "test")
    calls = []
    monkeypatch.setattr(client, "_call", lambda params: calls.append(params) or {"status": True})
    client.set_download_limit(50)
    assert calls == [{"mode": "config", "name": "speedlimit", "value": 101}]
    assert not limit_drifted(101, 50, client.normalized_limit, "sab download")
    assert limit_drifted(102, 101, client.normalized_limit, "sab download")
