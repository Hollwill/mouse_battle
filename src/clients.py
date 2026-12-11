"""Synchronous client for the DatsEscape game API."""

import json
import time
from collections import deque
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from pathlib import Path
from threading import Lock
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

from pydantic import TypeAdapter

from .schemas import ArenaResponse, LogEntry, MoveResponse, RoundsResponse

TEST_SERVER = "https://games-test.datsteam.dev"
PRODUCTION_SERVER = "https://games.datsteam.dev"
_LOG_ENTRIES = TypeAdapter(list[LogEntry])


class DatsEscapeAPIError(Exception):
    """An HTTP error returned by the game server."""

    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self.payload = payload
        super().__init__(f"DatsEscape API returned HTTP {status}")


class DatsEscapeClient:
    """Reuse one client per team token to share its three-request limit."""

    def __init__(
        self, token: str, base_url: str = TEST_SERVER, *, timeout: float = 1.0
    ) -> None:
        if not token.strip():
            raise ValueError("A team token is required")

        server = urlsplit(base_url)
        if (
            server.scheme not in {"http", "https"}
            or not server.hostname
            or server.username is not None
            or server.path not in {"", "/"}
            or server.query
            or server.fragment
        ):
            raise ValueError("base_url must be an HTTP or HTTPS origin")

        connection_class = HTTPSConnection if server.scheme == "https" else HTTPConnection
        self._connection = connection_class(server.hostname, server.port, timeout=timeout)
        self._headers = {"X-Auth-Token": token, "Accept": "application/json"}
        self._request_starts: deque[float] = deque(maxlen=3)
        self._lock = Lock()

    def __enter__(self) -> DatsEscapeClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def get_arena(self) -> ArenaResponse:
        response = self._request("GET", "/api/arena")
        if response:
            snapshot_path = Path("local/map.json")
            snapshot_path.parent.mkdir(exist_ok=True)
            snapshot_path.write_bytes(response)
        return ArenaResponse.model_validate_json(response)

    def move(
        self,
        round_id: str,
        turn_no: int,
        mice: Sequence[Mapping[str, Any]] = (),
        *,
        recall: bool = False,
    ) -> MoveResponse:
        """Submit commands using the round and turn from the arena snapshot."""
        payload = {"roundId": round_id, "turnNo": turn_no, "mice": list(mice)}
        if recall:
            payload["recall"] = True
        return MoveResponse.model_validate_json(self._request("POST", "/api/move", payload))

    def get_logs(self) -> list[LogEntry]:
        return _LOG_ENTRIES.validate_json(self._request("GET", "/api/logs"))

    def get_rounds(self) -> RoundsResponse:
        return RoundsResponse.model_validate_json(self._request("GET", "/api/rounds"))

    def _request(self, method: str, path: str, payload: Any = None) -> bytes:
        headers = self._headers.copy()
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        with self._lock:
            self._wait_for_request_slot()
            try:
                self._connection.request(method, path, body=body, headers=headers)
                response = self._connection.getresponse()
                raw_body = response.read()
            except (OSError, HTTPException):
                self._connection.close()
                raise

        if not 200 <= response.status < 300:
            try:
                error_payload = json.loads(raw_body)
            except (ValueError, UnicodeError):
                error_payload = raw_body.decode("utf-8", errors="replace")
            raise DatsEscapeAPIError(response.status, error_payload)

        return raw_body

    def _wait_for_request_slot(self) -> None:
        while len(self._request_starts) == self._request_starts.maxlen:
            delay = self._request_starts[0] + 1.0 - time.monotonic()
            if delay <= 0:
                break
            time.sleep(delay)
        self._request_starts.append(time.monotonic())
