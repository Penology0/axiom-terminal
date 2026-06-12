"""Local Band room — offline emulation of the Band platform message layer.

Runs the SAME `SimpleAdapter` agents that connect to Band Cloud, but routes
messages in-process so the whole workflow works with zero credentials.

Faithful to the platform semantics documented in the band-sdk:
  - Agents are room participants identified by handle.
  - An agent's `on_message()` fires ONLY when a message @mentions it
    (`message_created` event routing).
  - Agents reply via `tools.send_message(content, mentions)`; mentioning a
    peer is what triggers that peer's turn.

`LocalAgentTools` implements the slice of `AgentToolsProtocol` our adapters
use; `LocalBandRoom` plays the platform's router. Swapping this module for
`band.Agent.create(...)` (see main.py --live) changes the transport only —
the agents and payloads are identical.
"""

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from band.core.simple_adapter import SimpleAdapter
from band.core.types import PlatformMessage


class LocalAgentTools:
    """Minimal AgentToolsProtocol implementation bound to one agent + room."""

    def __init__(self, room: "LocalBandRoom", agent_handle: str):
        self._room = room
        self._handle = agent_handle

    async def send_message(
        self, content: str, mentions: list | None = None
    ) -> dict[str, Any]:
        msg = await self._room.post(
            sender_name=self._handle,
            sender_type="agent",
            content=content,
            mentions=[m if isinstance(m, str) else m.get("identifier", "") for m in (mentions or [])],
        )
        return {"id": msg.id, "content": content, "mentions": mentions or []}

    async def send_event(
        self, content: str, message_type: str, metadata: dict | None = None
    ) -> dict[str, Any]:
        self._room.events.append(
            {"sender": self._handle, "type": message_type, "content": content}
        )
        return {"ok": True}

    @property
    def participants(self) -> list[Any]:
        return [{"name": h, "type": "agent"} for h in self._room.adapters]

    async def get_participants(self) -> list[Any]:
        return self.participants


class LocalBandRoom:
    """In-process stand-in for a Band chatroom + the platform's mention router."""

    def __init__(self, room_id: str = "macro-fund-war-room", verbose: bool = True):
        self.room_id = room_id
        self.verbose = verbose
        self.adapters: dict[str, SimpleAdapter] = {}
        self.tools: dict[str, LocalAgentTools] = {}
        self.transcript: list[PlatformMessage] = []
        self.events: list[dict] = []
        self._queue: asyncio.Queue = asyncio.Queue()
        self._bootstrapped: set[str] = set()

    def add_agent(self, handle: str, adapter: SimpleAdapter) -> None:
        adapter.agent_name = handle
        self.adapters[handle] = adapter
        self.tools[handle] = LocalAgentTools(self, handle)

    async def post(
        self,
        sender_name: str,
        content: str,
        mentions: list[str],
        sender_type: str = "user",
    ) -> PlatformMessage:
        """Append a message to the room and enqueue it for mention routing."""
        msg = PlatformMessage(
            id=f"msg-{len(self.transcript) + 1}-{uuid.uuid4().hex[:8]}",
            room_id=self.room_id,
            content=content,
            sender_id=f"{sender_type}:{sender_name}",
            sender_type=sender_type,
            sender_name=sender_name,
            message_type="message",
            metadata={},
            created_at=datetime.now(timezone.utc),
        )
        self.transcript.append(msg)
        if self.verbose:
            self._print_message(msg, mentions)
        await self._queue.put((msg, mentions))
        return msg

    async def run_until_idle(self) -> None:
        """Dispatch queued messages to mentioned agents until no work remains.

        Mirrors the platform: only @mentioned participants are triggered,
        and never by their own messages.
        """
        while not self._queue.empty():
            msg, mentions = await self._queue.get()
            for handle in mentions:
                adapter = self.adapters.get(handle)
                if adapter is None or handle == msg.sender_name:
                    continue  # humans / unknown handles / self-mentions
                await adapter.on_message(
                    msg=msg,
                    tools=self.tools[handle],
                    history=[],
                    participants_msg=None,
                    contacts_msg=None,
                    is_session_bootstrap=handle not in self._bootstrapped,
                    room_id=self.room_id,
                )
                self._bootstrapped.add(handle)

    def _print_message(self, msg: PlatformMessage, mentions: list[str]) -> None:
        at = " ".join(f"@{m}" for m in mentions) or "(no mentions)"
        kind = ""
        try:
            data = json.loads(msg.content)
            kind = f" :: {data.get('kind', 'json')}"
        except (json.JSONDecodeError, TypeError):
            pass
        print(f"\n--- [{msg.id}] {msg.sender_name} -> {at}{kind} " + "-" * 20)
        try:
            print(json.dumps(json.loads(msg.content), indent=2))
        except (json.JSONDecodeError, TypeError):
            print(msg.content)
