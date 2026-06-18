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

import json
import os
from datetime import datetime, timezone
from typing import Any

# Load .env so this module works when run directly (e.g. `python oracle_agent.py`),
# not just when launched via main.py. Idempotent; does not override set vars.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from band.core.simple_adapter import SimpleAdapter
from band.core.types import PlatformMessage

AGENT_NAME = "oracle_agent"
# Band handle of the downstream agent (override if your Band workspace
# registered the agent under a different handle).
ANALYST_HANDLE = os.getenv("ANALYST_HANDLE", "analyst_agent")

ORACLE_MODEL = "claude-opus-4-8"
MIN_SOURCES = 3  # Phase 2: conflict resolution needs >= 3 distinct reputable sources

TAVILY_QUERY = (
    "breaking macroeconomic news: central bank decisions, inflation, "
    "interest rates, GDP, employment"
)

ORACLE_SYSTEM = """\
You are the Oracle agent of a regulated macro hedge fund. You receive raw news
search results and must produce a signed Trust Payload for one event.

You operate at Phase 2 standard: you do not merely corroborate a fact, you
adjudicate DISAGREEMENT between sources and quantify the resulting market
volatility. Reason across AT LEAST 3 distinct, reputable sources before you
commit to an assessment; if fewer than 3 usable sources are present, say so in
your reasoning and score trust accordingly.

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
- conflict_analysis: explicitly identify and SYNTHESIZE the conflicting
  viewpoints across the sources. Name the bullish vs. bearish reads, or the
  divergent economic forecasts / policy interpretations, and attribute each
  stance to the outlet(s) holding it. If the sources are in strong agreement,
  state that there is consensus and that divergence is low. 2-4 sentences,
  auditable — a regulator will read this.
- market_volatility_score: integer 1-10. A SYNTHETIC market-stress read where
  1 = calm/orderly and 10 = extreme panic or systemic crisis. Drive it off two
  factors: (a) the SEVERITY of the event (a routine data print is low; an
  emergency rate move, default, or shock is high) and (b) the DIVERGENCE among
  the sources (broad agreement dampens the score; sharp bullish/bearish
  conflict or contradictory forecasts pushes it up). Calm consensus on minor
  news ≈ 1-3; material news with normal disagreement ≈ 4-6; severe news with
  significant source conflict ≈ 7-8; crisis with chaotic/contradictory
  reporting ≈ 9-10.
- raw_data: a brief evidence summary citing the key facts/figures and which
  sources reported them.
Base everything strictly on the provided sources."""

TRUST_SCHEMA = {
    "type": "object",
    "properties": {
        "event": {"type": "string", "description": "One-sentence factual event description."},
        "trust_score": {"type": "integer", "description": "Evidence reliability, 0-100."},
        "cross_references": {"type": "integer", "description": "Independent corroborating sources."},
        "conflict_analysis": {
            "type": "string",
            "description": (
                "Synthesis of agreeing vs. conflicting viewpoints across sources "
                "(bullish vs. bearish, divergent forecasts), each attributed to "
                "its outlet; or an explicit statement of consensus."
            ),
        },
        "market_volatility_score": {
            "type": "integer",
            "description": (
                "Synthetic market-stress score 1-10 (1 = calm, 10 = extreme "
                "panic/crisis), driven by event severity and source divergence."
            ),
        },
        "raw_data": {"type": "string", "description": "Evidence summary with key facts."},
    },
    "required": [
        "event",
        "trust_score",
        "cross_references",
        "conflict_analysis",
        "market_volatility_score",
        "raw_data",
    ],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# Cryptographic signing primitives (now shared via trust.py for the whole chain)
# --------------------------------------------------------------------------
# The canonical signing logic lives in trust.py so the Analyst and Portfolio
# sign/verify with the exact same digest. `verify_payload` is re-exported here
# for backward compatibility (analyst_agent imports it from oracle_agent).
from trust import sign_payload, verify_payload  # noqa: E402

# Back-compat alias for the module-private name used elsewhere in this file.
_sign_payload = sign_payload


# --------------------------------------------------------------------------
# Data generators: live (Tavily + Claude) and mock
# --------------------------------------------------------------------------

def _require_key(name: str) -> str:
    """Return env var `name`, or raise an actionable error if it's missing."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"{name} is not set. Add it to .env (with python-dotenv installed), "
            f"export it in your shell, or set USE_MOCK_ORACLE=true for offline mode."
        )
    return value


def _live_trust_payload() -> dict:
    """Tavily news search -> Claude reliability evaluation -> signed payload."""
    from tavily import TavilyClient
    import anthropic

    tavily = TavilyClient(api_key=_require_key("TAVILY_API_KEY"))
    search = tavily.search(
        query=TAVILY_QUERY,
        topic="news",
        time_range="day",
        search_depth="advanced",
        max_results=6,
    )
    results = search.get("results", [])
    # Phase 2 requires conflict resolution across multiple reputable sources;
    # fewer than 3 distinct sources cannot support that analysis.
    if len(results) < MIN_SOURCES:
        raise RuntimeError(
            f"Tavily returned {len(results)} source(s) for the macro news query; "
            f"need at least {MIN_SOURCES} for conflict-resolution analysis."
        )

    sources_for_llm = [
        {
            "title": r.get("title"),
            "url": r.get("url"),
            "published": r.get("published_date"),
            "content": (r.get("content") or "")[:1500],
        }
        for r in results
    ]

    _require_key("ANTHROPIC_API_KEY")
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
        "conflict_analysis": assessment["conflict_analysis"],
        "market_volatility_score": max(1, min(10, int(assessment["market_volatility_score"]))),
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
        "conflict_analysis": (
            "MOCK: Reuters, WSJ and Bloomberg read the surprise hike as decisively "
            "hawkish and bearish for risk assets; CNBC frames it as a near-term "
            "growth shock; FT strikes a more bullish note, arguing decisive action "
            "now lowers terminal-rate uncertainty. Material divergence on the "
            "growth path despite consensus on the hike itself."
        ),
        "market_volatility_score": int(os.getenv("MOCK_VOLATILITY_SCORE", "7")),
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
