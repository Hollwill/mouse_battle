"""Keep the latest team logs for the current arena round."""

import logging
from http.client import HTTPException

from src.clients import DatsEscapeAPIError, DatsEscapeClient
from src.schemas import LogEntry

logger = logging.getLogger(__name__)


class MouseLogs:
    def __init__(self, client: DatsEscapeClient) -> None:
        self._client = client
        self._round_id: str | None = None
        self._entries: list[LogEntry] = []

    @property
    def entries(self) -> list[LogEntry]:
        return self._entries

    def update(self, round_id: str) -> dict:
        if round_id != self._round_id:
            self._round_id = round_id
            self._entries = []

        snapshot = {}
        try:
            self._entries = self._client.get_logs()
        except (DatsEscapeAPIError, OSError, HTTPException, ValueError) as exc:
            snapshot["mouseLogsUnavailable"] = True
            logger.warning("Не удалось обновить журнал мышей (%s)", type(exc).__name__)

        snapshot["mouseLogs"] = [
            {"time": entry.time, "message": entry.message} for entry in self._entries
        ]
        return snapshot
