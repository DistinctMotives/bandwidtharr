import pytest

from bandwidtharr.link_detector import (
    BACKUP,
    PRIMARY,
    AsnMatchDetector,
    LinkStateTracker,
    NullDetector,
    build_link_detector,
    classify_isp,
    next_link_check_decision,
)


def test_classify_isp_backup_match_is_backup():
    assert classify_isp("Starlink Internet Services", "Starlink") == BACKUP


def test_classify_isp_no_match_is_primary():
    # unrecognized ISP with no backup match -> fails safe toward primary,
    # not toward backup
    assert classify_isp("Comcast Cable", "Starlink") == PRIMARY


def test_classify_isp_no_backup_configured_is_primary():
    assert classify_isp("Anything At All", "") == PRIMARY


def test_classify_isp_case_insensitive_and_multi_value():
    assert classify_isp("T-Mobile 5G Home Internet", "starlink, t-mobile") == BACKUP


def test_link_state_tracker_requires_confirm_count_before_flipping():
    tracker = LinkStateTracker(confirm_count=3)
    assert tracker.observe(BACKUP) == PRIMARY
    assert tracker.observe(BACKUP) == PRIMARY
    assert tracker.observe(BACKUP) == BACKUP


def test_link_state_tracker_resets_pending_on_alternating_readings():
    tracker = LinkStateTracker(confirm_count=2)
    assert tracker.observe(BACKUP) == PRIMARY
    assert tracker.observe(PRIMARY) == PRIMARY  # resets the pending backup count
    assert tracker.observe(BACKUP) == PRIMARY  # back to 1, not 2
    assert tracker.observe(BACKUP) == BACKUP


def test_link_state_tracker_flips_back_with_same_confirm_count():
    tracker = LinkStateTracker(confirm_count=2, initial=BACKUP)
    assert tracker.observe(PRIMARY) == BACKUP
    assert tracker.observe(PRIMARY) == PRIMARY


def test_link_state_tracker_matching_reading_clears_pending_immediately():
    tracker = LinkStateTracker(confirm_count=5)
    assert tracker.observe(PRIMARY) == PRIMARY
    assert tracker.observe(BACKUP) == PRIMARY
    assert tracker.observe(PRIMARY) == PRIMARY


def test_next_link_check_not_due_before_schedule():
    due, interval = next_link_check_decision(
        now=100, next_link_check=110, is_active=False, active_interval=30, idle_interval=900,
    )
    assert due is False


def test_next_link_check_due_when_schedule_reached_idle():
    due, interval = next_link_check_decision(
        now=110, next_link_check=110, is_active=False, active_interval=30, idle_interval=900,
    )
    assert due is True
    assert interval == 900


def test_next_link_check_due_when_schedule_reached_active():
    due, interval = next_link_check_decision(
        now=110, next_link_check=110, is_active=True, active_interval=30, idle_interval=900,
    )
    assert due is True
    assert interval == 30


def test_next_link_check_pulls_forward_stale_idle_schedule_when_active_resumes():
    # Regression test: a check made while idle can schedule the next one
    # minutes out (idle_interval). If downloads resume before then, don't
    # wait out the stale schedule -- it should become due immediately, on
    # the active (not idle) cadence.
    due, interval = next_link_check_decision(
        now=100, next_link_check=980, is_active=True, active_interval=30, idle_interval=900,
    )
    assert due is True
    assert interval == 30


def test_next_link_check_not_pulled_forward_while_still_idle():
    due, interval = next_link_check_decision(
        now=100, next_link_check=980, is_active=False, active_interval=30, idle_interval=900,
    )
    assert due is False


def test_build_link_detector_none_by_default():
    assert isinstance(build_link_detector({}), NullDetector)


def test_build_link_detector_explicit_none():
    assert isinstance(build_link_detector({"LINK_DETECTOR": "none"}), NullDetector)


def test_build_link_detector_unknown_kind_raises():
    with pytest.raises(ValueError):
        build_link_detector({"LINK_DETECTOR": "bogus"})


def test_build_link_detector_requires_backup_isp_match():
    with pytest.raises(ValueError):
        build_link_detector({"LINK_DETECTOR": "public_ip"})


def test_build_link_detector_defaults_to_asn_match():
    detector = build_link_detector({"LINK_DETECTOR": "public_ip", "BACKUP_ISP_MATCH": "Starlink"})
    assert isinstance(detector, AsnMatchDetector)




def test_asn_lookup_failure_redacts_public_ip(monkeypatch):
    import bandwidtharr.link_detector as ld

    monkeypatch.setattr(ld, "_query_a_record", lambda *a, **k: "203.0.113.7")

    def failing_txt(hostname, *a, **k):
        raise ValueError(f"no matching record found in response for {hostname} (ip 203.0.113.7)")

    monkeypatch.setattr(ld, "_query_txt_record", failing_txt)
    detector = AsnMatchDetector("myip.opendns.com", "208.67.222.222", "Starlink")

    with pytest.raises(RuntimeError) as exc_info:
        detector.check()

    message = str(exc_info.value)
    assert "203.0.113.7" not in message
    assert "7.113.0.203" not in message
    assert "***" in message
    assert exc_info.value.__cause__ is None and exc_info.value.__suppress_context__


@pytest.mark.parametrize("rcode, name", [(2, "SERVFAIL"), (3, "NXDOMAIN"), (5, "REFUSED"), (9, "RCODE 9")])
def test_dns_error_rcode_raises_clear_error(monkeypatch, rcode, name):
    import struct

    import bandwidtharr.link_detector as ld

    monkeypatch.setattr(ld.random, "randint", lambda a, b: 0x1234)

    class FakeSocket:
        def settimeout(self, timeout):
            pass

        def sendto(self, packet, addr):
            pass

        def recvfrom(self, size):
            # response bit + recursion flags, the given RCODE, no records
            return struct.pack("!HHHHHH", 0x1234, 0x8180 | rcode, 0, 0, 0, 0), ("208.67.222.222", 53)

        def close(self):
            pass

    monkeypatch.setattr(ld.socket, "socket", lambda *a, **k: FakeSocket())

    with pytest.raises(ValueError, match=f"failed: {name}"):
        ld._query_a_record("myip.opendns.com", "208.67.222.222", 1.0)


def test_asn_queries_use_cloudflare_not_dns_resolver(monkeypatch):
    import bandwidtharr.link_detector as ld

    a_resolvers, txt_resolvers = [], []

    def fake_a(hostname, resolver, timeout):
        a_resolvers.append(resolver)
        return "203.0.113.7"

    def fake_txt(hostname, resolver, timeout):
        txt_resolvers.append(resolver)
        return "64500 | 203.0.113.0/24 | NO | ripencc | 2020-01-01" if "origin" in hostname else "64500 | NO | ripencc | 2020-01-01 | EXAMPLE-AS Example ISP, NO"

    monkeypatch.setattr(ld, "_query_a_record", fake_a)
    monkeypatch.setattr(ld, "_query_txt_record", fake_txt)
    reading, detail = AsnMatchDetector("myip.opendns.com", "208.67.222.222", "Starlink").check()

    assert detail == "EXAMPLE-AS Example ISP, NO"  # ISP only: the dashboard must never show the IP

    assert a_resolvers == ["208.67.222.222"]
    assert txt_resolvers == ["1.1.1.1", "1.1.1.1"]


@pytest.mark.parametrize("name", [
    b"\x00", b"\x03www\x00", b"\xc0\x0c", b"\x03www\xc0\x0c",
    b"\x03www\x03foo\xc0\x0c",
])
def test_skip_name_stops_after_end_or_compressed_suffix(name):
    from bandwidtharr.link_detector import _skip_name

    prefix = bytes(12) + b"\x03org\x00"
    assert _skip_name(prefix + name + b"extra", len(prefix)) == len(prefix) + len(name)


@pytest.mark.parametrize("name", [b"", b"\x03ww", b"\x03www\xc0", b"\x80"])
def test_skip_name_rejects_invalid_names(name):
    from bandwidtharr.link_detector import _skip_name

    with pytest.raises(ValueError):
        _skip_name(name, 0)


@pytest.mark.parametrize("invalid", [
    "", "64500 | NO | ripencc | 2020-01-01",
    "64500 | NO | ripencc | 2020-01-01 |  ",
    "64501 | NO | ripencc | 2020-01-01 | Other ISP",
])
def test_incomplete_organization_is_not_cached(monkeypatch, invalid):
    import bandwidtharr.link_detector as ld

    origin = "64500 | 203.0.113.0/24 | NO | ripencc | 2020-01-01"
    valid = "64500 | NO | ripencc | 2020-01-01 | Example ISP"
    records = iter([origin, invalid, origin, valid])
    monkeypatch.setattr(ld, "_query_a_record", lambda *args: "203.0.113.7")
    monkeypatch.setattr(ld, "_query_txt_record", lambda *args: next(records))
    detector = AsnMatchDetector("host", "resolver", "Example")
    with pytest.raises(RuntimeError, match="organization"):
        detector.check()
    assert detector.check() == (BACKUP, "Example ISP")


def test_truncated_org_txt_cannot_be_classified(monkeypatch):
    import bandwidtharr.link_detector as ld

    monkeypatch.setattr(ld, "_dns_query", lambda *args: b"\x08short")
    with pytest.raises(ValueError, match="truncated"):
        ld._query_txt_record("host", "resolver", 1)


def test_idle_confirmation_keeps_fast_cadence_across_lookup_failure():
    from unittest.mock import Mock

    from bandwidtharr.main import Config, Controller
    from bandwidtharr.state import SharedState

    cfg = Config(total=10000000, backup_total=1000000, link_detector_kind="public_ip")
    detector = Mock()
    detector.check.side_effect = [(BACKUP, "ISP"), TimeoutError(), (BACKUP, "ISP")]
    controller = Controller(cfg, None, None, detector, SharedState())
    for now in (0, 30):
        controller._maybe_check_link(now, now, is_active=False)
        assert controller.link_tracker.confirmed == PRIMARY
        assert controller.next_link_check == now + 30
    controller._maybe_check_link(60, 60, is_active=False)
    assert controller.link_tracker.confirmed == BACKUP
