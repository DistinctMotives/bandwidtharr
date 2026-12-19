import pytest

from bandwidtharr.qbittorrent import QBittorrentClient


class FakeResponse:
    def __init__(self, status_code=200, text="", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json = json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._json


def test_login_rejected_credentials_raise_clear_error(monkeypatch):
    client = QBittorrentClient("http://qbit.example", username="admin", password="wrong")
    monkeypatch.setattr(client.session, "post", lambda *a, **k: FakeResponse(200, "Fails."))

    with pytest.raises(RuntimeError, match="login failed"):
        client.get_download_speed()
    assert client._logged_in is False


def test_login_success_then_request(monkeypatch):
    client = QBittorrentClient("http://qbit.example", username="admin", password="right")
    monkeypatch.setattr(client.session, "post", lambda *a, **k: FakeResponse(200, "Ok."))
    monkeypatch.setattr(
        client.session, "request",
        lambda *a, **k: FakeResponse(200, json_data={"dl_info_speed": 1234}),
    )

    assert client.get_download_speed() == 1234.0
    assert client._logged_in is True


def test_expired_session_relogs_in_and_retries(monkeypatch):
    client = QBittorrentClient("http://qbit.example", username="admin", password="right")
    logins = []
    monkeypatch.setattr(client.session, "post", lambda *a, **k: logins.append(1) or FakeResponse(200, "Ok."))
    responses = iter([FakeResponse(403), FakeResponse(200, json_data={"dl_info_speed": 5})])
    monkeypatch.setattr(client.session, "request", lambda *a, **k: next(responses))
    client._logged_in = True  # a previously valid session cookie that has since expired

    assert client.get_download_speed() == 5.0
    assert len(logins) == 1


def test_no_credentials_never_logs_in(monkeypatch):
    client = QBittorrentClient("http://qbit.example")

    def fail_post(*a, **k):
        raise AssertionError("login should not be attempted without credentials")

    monkeypatch.setattr(client.session, "post", fail_post)
    monkeypatch.setattr(
        client.session, "request",
        lambda *a, **k: FakeResponse(200, json_data={"dl_info_speed": 0}),
    )

    assert client.get_download_speed() == 0.0


def test_speed_poll_captures_limits(monkeypatch):
    client = QBittorrentClient("http://qbit.example")
    info = {"dl_info_speed": 42, "dl_rate_limit": 12345, "up_rate_limit": 0}
    monkeypatch.setattr(client, "_request", lambda *a: FakeResponse(json_data=info))
    assert client.get_download_speed() == 42
    assert (client.download_limit, client.upload_limit) == (12345, 0)


@pytest.mark.parametrize("actual,target,drift", [
    (1024, 1, False), (1024, 1900, False), (1900, 1900, False),
    (2048, 1900, True), (0, 1, True), (0, 0, False), (1024, 0, True),
])
def test_kib_limit_normalization(actual, target, drift):
    from bandwidtharr.main import limit_drifted

    assert limit_drifted(actual, target, QBittorrentClient.normalized_limit, "qbit download") is drift


def test_missing_readback_is_logged(caplog):
    from bandwidtharr.main import limit_drifted

    with caplog.at_level("DEBUG"):
        assert not limit_drifted(None, 100, QBittorrentClient.normalized_limit, "qbit upload")
    assert "qbit upload limit readback unavailable" in caplog.text
