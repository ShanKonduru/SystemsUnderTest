"""How the server talks to the station hardware: the digital twin's HTTP API (``PHARMACY_TWIN_URL``).

The server never imports the twin. A proxy can sit between them, and a real cabinet could stand behind the same API.
"""

from __future__ import annotations

from typing import Any

import httpx


class TwinOffline(Exception):
    """The twin did not answer."""


class TwinRefused(Exception):
    """The twin answered with an error (for example a drawer opened out of order)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class TwinClient:
    def __init__(self, base_url: str, http: httpx.Client | None = None, timeout: float = 3.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.http = http or httpx.Client(timeout=timeout)

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = self.http.request(method, self.base_url + path, json=body)
        except httpx.HTTPError as exc:
            raise TwinOffline(str(exc)) from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            raise TwinRefused(response.status_code, str(data.get("detail") or response.reason_phrase))
        return data

    def events(self, since: int) -> dict[str, Any]:
        return self._call("GET", f"/api/events?since={since}")

    def unlock(self, cabinet: str) -> None:
        self._call("POST", "/api/cabinet/unlock", {"cabinet": cabinet})

    def section(self, cabinet: str, section: int) -> None:
        self._call("POST", "/api/cabinet/section", {"cabinet": cabinet, "section": section})

    def drawer(self, cabinet: str, section: int, drawer: int) -> None:
        self._call("POST", "/api/cabinet/drawer", {"cabinet": cabinet, "section": section, "drawer": drawer})

    def open_bin(self, bin_id: str) -> None:
        self._call("POST", "/api/cabinet/bin", {"bin": bin_id})

    def take(self, bin_id: str, quantity: int) -> int:
        return int(self._call("POST", "/api/cabinet/take", {"bin": bin_id, "quantity": quantity})["left"])

    def close(self) -> None:
        self._call("POST", "/api/cabinet/close")
