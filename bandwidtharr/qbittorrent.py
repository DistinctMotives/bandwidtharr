import requests


class QBittorrentClient:
    def __init__(self, base_url: str, username: str | None = None, password: str | None = None, timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        self.session = requests.Session()
        self.download_limit: int | None = None
        self.upload_limit: int | None = None
        self._logged_in = False

    def _login(self) -> None:
        if not (self.username and self.password):
            return
        resp = self.session.post(
            f"{self.base_url}/api/v2/auth/login",
            data={"username": self.username, "password": self.password},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        # qBittorrent answers bad credentials with a plain 200 and a "Fails."
        # body, not an HTTP error -- without this check the client would
        # believe it's logged in, and every later call would just surface a
        # generic 403 instead of the actual cause.
        if resp.text.strip() == "Fails.":
            raise RuntimeError("qBittorrent login failed: check QBIT_USER/QBIT_PASS")
        self._logged_in = True

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        if self.username and not self._logged_in:
            self._login()
        resp = self.session.request(method, f"{self.base_url}{path}", timeout=self.timeout, **kwargs)
        if resp.status_code == 403 and self.username:
            self._logged_in = False
            self._login()
            resp = self.session.request(method, f"{self.base_url}{path}", timeout=self.timeout, **kwargs)
        resp.raise_for_status()
        return resp

    @staticmethod
    def normalized_limit(value: int) -> int:
        """qBittorrent stores whole KiB/s, with one KiB/s minimum when capped."""
        return max(1, value // 1024) * 1024 if value > 0 else 0

    def get_download_speed(self) -> float:
        """Current download speed in bytes/sec."""
        info = self._request("GET", "/api/v2/transfer/info").json()
        self.download_limit = info.get("dl_rate_limit")
        self.upload_limit = info.get("up_rate_limit")
        return float(info["dl_info_speed"])

    def set_download_limit(self, limit_bytes_per_sec: int) -> None:
        self._request(
            "POST",
            "/api/v2/transfer/setDownloadLimit",
            data={"limit": int(limit_bytes_per_sec)},
        )

    def set_upload_limit(self, limit_bytes_per_sec: int) -> None:
        self._request(
            "POST",
            "/api/v2/transfer/setUploadLimit",
            data={"limit": int(limit_bytes_per_sec)},
        )
