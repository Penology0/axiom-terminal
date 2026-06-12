"""Oracle Agent — The Data Gatherer (Band SDK participant).

Phase 1 (LIVE) + Phase 4 Band integration.

The agent is implemented as a Band `SimpleAdapter`: the platform triggers
`on_message()` whenever this agent is @mentioned in a room, and the agent
hands off downstream by posting its signed Trust Payload back to the room
via `tools.send_message(..., mentions=[ANALYST_HANDLE])`. The mention is
what routes the payload to the Analyst and triggers its turn — no direct
Python calls between agents.

Live mode (default, requires TAVILY_API_KEY + ANTHROPIC_API_KEY):
    1. Tavily news search for breaking macroeconomic events.
    2. Claude evaluates the sources' reliability and cross-corroboration,
       producing the Trust Payload fields (event, trust_score,
       cross_references, raw_data) as structured JSON.
    3. The payload is signed with a SHA-256 `payload_id`.

Mock mode (USE_MOCK_ORACLE=true / mock=True): deterministic dummy payload,
kept for offline demos. MOCK_TRUST_SCORE=55 demos the Analyst's trust gate.

Trust Payload contract (SYSTEM_ARCHITECTURE.md §1):
    {"event": "...", "trust_score": 88, "cross_references": 5, "raw_data": "..."}
plus verifiability fields: payload_id (SHA-256), agent, timestamp, sources.
"""

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any

from band.core.simple_adapter import SimpleAdapter
from band.core.types import PlatformMessage

AGENT_NAME = "oracle_agent"
# Band handle of the downstream agent (override if your Band workspace
# registered the agent under a different handle).
ANALYST_HANDLE = os.getenv("ANALYST_HANDLE", "analyst_agent")

ORACLE_MODEL = "claude-opus-4-8"

TAVILY_QUERY = (
    "breaking macroeconomic news: central bank decisions, inflation, "
    "interest rates, GDP, employment"
)

ORACLE_SYSTEM = """\
You are the Oracle agent of a regulated macro hedge fund. You receive raw news
search results and must produce a verifiable Trust Payload for one event.

Rules:
- Select the single most significant breaking MACROECONOMIC event in the
  sources (central banks, inflation, rates, GDP, employment, fiscal policy).
- event: one factual sentence describing the event. No speculation.
- trust_score: integer 0-100. Score reliability of the evidence: how many
  independent reputable sources corroborate the same fact, source quality,
  recency, and internal consistency. A single-source or low-quality claim
  must score below 70. Multiple major outlets reporting the same concrete
  fact scores 80+.
- cross_references: integer — the number of provided sources that
  independently corroborate the chosen event.
- raw_data: a brief evidence summary citing the key facts/figures and which
  sources reported them.
Base everything strictly on the provided sources."""

TRUST_SCHEMA = {
    "type": "object",
    "properties": {
        "event": {"type": "string", "description": "One-sentence factual event description."},
        "trust_score": {"type": "integer", "description": "Evidence reliability, 0-100."},
        "cross_references": {"type": "integer", "description": "Independent corroborating sources."},
        "raw_data": {"type": "string", "description": "Evidence summary with key facts."},
    },
    "required": ["event", "trust_score", "cross_references", "raw_data"],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# Pure verifiable-trust primitives (unchanged)
# --------------------------------------------------------------------------

def _sign_payload(payload: dict) -> dict:
    """Attach a SHA-256 `payload_id` over the canonical JSON of the payload.

    Any downstream agent (or a human auditor) can recompute the hash from
    the payload content and confirm it was not altered in transit — this
    survives serialization through Band because the hash is derived from
    the payload's content, not from any in-process object identity.
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return {"payload_id": payload_id, **payload}


def verify_payload(signed_payload: dict) -> bool:
    """Recompute the hash of a signed payload and check it matches payload_id."""
    payload = {k: v for k, v in signed_payload.items() if k != "payload_id"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return signed_payload.get("payload_id") == expected


# --------------------------------------------------------------------------
# Data generators: live (Tavily + Claude) and mock
# --------------------------------------------------------------------------

def _live_trust_payload() -> dict:
    """Tavily news search -> Claude reliability evaluation -> signed payload."""
    from tavily import TavilyClient
    import anthropic

    tavily = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])
    search = tavily.search(
        query=TAVILY_QUERY,
        topic="news",
        time_range="day",
        search_depth="advanced",
        max_results=5,
    )
    results = search.get("results", [])
    if not results:
        raise RuntimeError("Tavily returned no results for the macro news query.")

    sources_for_llm = [
        {
            "title": r.get("title"),
            "url": r.get("url"),
            "published": r.get("published_date"),
            "content": (r.get("content") or "")[:1500],
        }
        for r in results
    ]

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    response = client.messages.create(
        model=ORACLE_MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        system=ORACLE_SYSTEM,
        messages=[
            {
                "role": "user",
                "content": (
                    "News search results (JSON):\n"
                    + json.dumps(sources_for_llm, indent=2)
                    + "\n\nProduce the Trust Payload fields."
                ),
            }
        ],
        output_config={"format": {"type": "json_schema", "schema": TRUST_SCHEMA}},
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("LLM declined the reliability evaluation request.")
    assessment = json.loads(
        next(b.text for b in response.content if b.type == "text")
    )

    payload = {
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": assessment["event"],
        "trust_score": int(assessment["trust_score"]),
        "cross_references": int(assessment["cross_references"]),
        "sources": [
            {"name": r.get("title"), "url": r.get("url")} for r in results
        ],
        "raw_data": assessment["raw_data"],
    }
    return _sign_payload(payload)


def _mock_trust_payload() -> dict:
    """Deterministic dummy Trust Payload, kept for offline demos."""
    payload = {
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": (
            "US Federal Reserve signals a surprise 50bps rate hike following "
            "hotter-than-expected CPI print of 4.1% YoY."
        ),
        "trust_score": int(os.getenv("MOCK_TRUST_SCORE", "88")),
        "cross_references": 5,
        "sources": [
            {"name": "MOCK: Reuters", "url": "https://example.com/reuters/fed-hike"},
            {"name": "MOCK: Bloomberg", "url": "https://example.com/bloomberg/cpi-print"},
            {"name": "MOCK: WSJ", "url": "https://example.com/wsj/fomc-statement"},
            {"name": "MOCK: FT", "url": "https://example.com/ft/rates-react"},
            {"name": "MOCK: CNBC", "url": "https://example.com/cnbc/market-selloff"},
        ],
        "raw_data": (
            "FOMC statement excerpt (mock): 'In light of persistent inflationary "
            "pressures, the Committee decided to raise the target range for the "
            "federal funds rate by 1/2 percentage point.' Corroborated across 5 "
            "independent outlets within a 15-minute window."
        ),
    }
    return _sign_payload(payload)


def fetch_macro_event(mock: bool = True) -> dict:
    """Fetch a breaking macroeconomic event and return a signed Trust Payload."""
    if mock:
        return _mock_trust_payload()
    return _live_trust_payload()


# --------------------------------------------------------------------------
# Band SDK adapter (Phase 4)
# --------------------------------------------------------------------------

class OracleAdapter(SimpleAdapter):
    """Band participant: any @mention asking for a scan kicks off the chain."""

    def __init__(self, *, mock: bool = True, analyst_handle: str | None = None):
        super().__init__()
        self.mock = mock
        self.analyst_handle = analyst_handle or ANALYST_HANDLE
        self.agent_name = AGENT_NAME

    async def on_message(
        self,
        msg: PlatformMessage,
        tools: Any,
        history: Any,
        participants_msg: str | None,
        contacts_msg: str | None,
        *,
        is_session_bootstrap: bool,
        room_id: str,
    ) -> None:
        if msg.sender_name == self.agent_name:
            return  # never react to our own posts

        import asyncio

        try:
            # Tavily/Anthropic clients are blocking; keep the event loop free.
            trust_payload = await asyncio.to_thread(fetch_macro_event, mock=self.mock)
        except Exception as exc:  # surface failures to the room, don't crash
            await tools.send_message(
                content=json.dumps(
                    {
                        "kind": "error",
                        "from": self.agent_name,
                        "in_reply_to": msg.id,
                        "payload": {"reason": f"Oracle data pipeline failed: {exc}"},
                    },
                    indent=2,
                ),
                mentions=[os.getenv("FUND_MANAGER_HANDLE", "fund_manager")],
            )
            return

        envelope = {
            "kind": "trust_payload",
            "from": self.agent_name,
            "in_reply_to": msg.id,
            "payload": trust_payload,
        }
        # The @mention routes the payload to the Analyst and triggers its turn.
        await tools.send_message(
            content=json.dumps(envelope, indent=2),
            mentions=[self.analyst_handle],
        )


if __name__ == "__main__":
    mock = os.getenv("USE_MOCK_ORACLE", "true").lower() != "false"
    print(json.dumps(fetch_macro_event(mock=mock), indent=2))
