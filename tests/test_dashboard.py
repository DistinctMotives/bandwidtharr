from test_main import Harness, link_harness
from bandwidtharr.link_detector import BACKUP, PRIMARY


def test_upload_error_is_separate_from_download_health_and_clears_on_retry(monkeypatch):
    h = Harness(qbit_upload_limit=100000)

    def fail_upload(limit):
        raise ConnectionError("upload unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(h.qbit, "set_upload_limit", fail_upload)
        snap = h.run()
        assert snap["qbit_ok"] and snap["sab_ok"]
        assert snap["qbit_upload_ok"] is False
        assert snap["qbit_upload_error"] == "upload unavailable"
    snap = h.run()
    assert snap["qbit_upload_ok"] is True
    assert snap["qbit_upload_error"] is None


def test_upload_health_unknown_when_disabled_or_unreachable():
    assert Harness().run()["qbit_upload_ok"] is None
    h = Harness(qbit_upload_limit=100000)
    h.qbit.reachable = False
    snap = h.run()
    assert snap["qbit_upload_ok"] is None
    assert snap["qbit_upload_error"] is None


def test_upload_error_clears_when_link_returns_to_applied_cap():
    h = link_harness(qbit_upload_limit=100000, qbit_upload_limit_backup=50000)
    h.run()
    h.qbit.fail_sets = True
    h.detector.reading = BACKUP
    assert h.run(2)["qbit_upload_ok"] is False
    h.detector.reading = PRIMARY
    snap = h.run(2)
    assert snap["qbit_upload_ok"] is True
    assert snap["qbit_upload_error"] is None
