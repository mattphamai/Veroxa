"""Real-time WebSocket connection manager for 1-on-1 chat, typing indicators, and presence."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        # match_id -> list of (user_id, websocket)
        self._rooms: dict[str, list[tuple[str, WebSocket]]] = defaultdict(list)

    async def connect(self, match_id: str, user_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._rooms[match_id].append((user_id, websocket))
        await self.broadcast(
            match_id,
            {"type": "presence", "match_id": match_id, "user_id": user_id, "online": True},
        )

    def disconnect(self, match_id: str, user_id: str, websocket: WebSocket) -> None:
        conns = self._rooms.get(match_id, [])
        self._rooms[match_id] = [
            (uid, ws) for uid, ws in conns if ws is not websocket
        ]
        if not self._rooms[match_id]:
            self._rooms.pop(match_id, None)

    async def broadcast(
        self,
        match_id: str,
        payload: dict[str, Any],
        *,
        exclude_ws: WebSocket | None = None,
    ) -> None:
        stale: list[WebSocket] = []
        for _uid, ws in list(self._rooms.get(match_id, [])):
            if exclude_ws is not None and ws is exclude_ws:
                continue
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        if stale:
            self._rooms[match_id] = [
                (uid, ws) for uid, ws in self._rooms.get(match_id, []) if ws not in stale
            ]

    def active_users_in_room(self, match_id: str) -> list[str]:
        return sorted({uid for uid, _ in self._rooms.get(match_id, [])})
