import requests


class SabnzbdClient:
    """
    SABnzbd's `Downloader.limit_speed(value)` (used by both the `mode=config`
    and `mode=queue` speedlimit API actions -- they're the same handler)
    disambiguates its `value` param itself: a bare number in 1-100 (or one
    ending in '%') is a PERCENTAGE of bandwidth_max; anything else is an
    absolute speed in literal bytes/sec (no suffix = bytes, confirmed by
    reading sabnzbd/downloader.py and misc.py:from_units directly). Sending
    "KB/s" numbers here was the actual bug: they were silently read as literal
    bytes, capping every "800 Mbps" attempt at ~95 KB/s. Always send raw
    bytes/sec, which matches what `speedlimit_abs` already reports on read.
    """

    def __init__(self, base_url: str, api_key: str, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.session = requests.Session()
        self.download_limit: int | None = None

    def _call(self, params: dict) -> dict:
        params = {**params, "apikey": self.api_key, "output": "json"}
        try:
            resp = self.session.get(f"{self.base_url}/sabnzbd/api", params=params, timeout=self.timeout)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.RequestException as e:
            # The apikey is in the query string, and requests embeds the full
            # URL in these exceptions' str() -- which is exactly what ends up
            # in logs and the (unauthenticated) dashboard's error fields on
            # any failure. Strip it so a connection hiccup doesn't leak the
            # key. `from None` so a future traceback dump can't reintroduce
            # it via the original exception's chained cause.
            raise RuntimeError(str(e).replace(self.api_key, "***")) from None

    def get_download_speed(self) -> float:
        """Current download speed in bytes/sec."""
        data = self._call({"mode": "queue"})
        raw = data["queue"].get("speedlimit_abs")
        self.download_limit = int(raw) if str(raw).isdigit() else None
        return float(data["queue"]["kbpersec"]) * 1024

    @staticmethod
    def normalized_limit(value: int) -> int:
        # A value that lands in 1-100 would be misread as a percentage instead
        # of an absolute speed, so nudge it just outside that band -- 101
        # bytes/sec is negligible next to any speed we'd realistically set.
        return max(101, value)

    def set_download_limit(self, limit_bytes_per_sec: int) -> None:
        value = self.normalized_limit(int(limit_bytes_per_sec))
        result = self._call({"mode": "config", "name": "speedlimit", "value": value})
        # Config writes can report a rejection in a successful HTTP response.
        # Don't copy arbitrary server messages to the dashboard.
        if not isinstance(result, dict) or result.get("status") is not True or result.get("error"):
            raise RuntimeError("SABnzbd did not confirm the speed limit change")
