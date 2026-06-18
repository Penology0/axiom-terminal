"""Analyst Agent — The Risk Evaluator (Band SDK participant).

Phase 2 (LIVE) + Phase 4 Band integration.

The agent is a Band `SimpleAdapter`. It is triggered when the Oracle's
message @mentions it; it parses the Trust Payload out of the message
content and enforces the signature + trust-score gate BEFORE any analysis:

    1. The payload's SHA-256 `payload_id` must verify (tamper check across
       the Band transfer — the hash is recomputed from the received JSON).
    2. `trust_score` must be >= TRUST_THRESHOLD (70), otherwise the
       workflow HALTS: a rejection is posted to the room mentioning the
       human fund manager, and the Portfolio agent is never mentioned —
       so it is never triggered. The halt is structural, not advisory.

Only after both checks pass does the (paid) LLM analysis run: Claude reads
the verified event and produces the Risk Payload (market_direction,
impacted_sector, justification) as schema-constrained JSON. The mock
keyword heuristic remains available for offline demos (no ANTHROPIC_API_KEY).

On approval it posts a Risk Payload mentioning the Portfolio agent,
carrying `parent_payload_id` so the chain of trust stays traceable.
"""

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

# Load .env so this module works when run directly (e.g. `python analyst_agent.py`),
# not just when launched via main.py. Idempotent; does not override set vars.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from band.core.simple_adapter import SimpleAdapter
from band.core.types import PlatformMessage

from trust import sign_payload, verify_payload

AGENT_NAME = "analyst_agent"
TRUST_THRESHOLD = 70
PORTFOLIO_HANDLE = os.getenv("PORTFOLIO_HANDLE", "portfolio_agent")
FUND_MANAGER_HANDLE = os.getenv("FUND_MANAGER_HANDLE", "fund_manager")

ANALYST_MODEL = "claude-opus-4-8"

# Sectors must match the Portfolio agent's book (portfolio_agent.DEFAULT_PORTFOLIO)
# plus "Broad Market" for diffuse/neutral calls.
SECTORS = ["Tech", "Energy", "Healthcare", "Bonds", "Cash", "Broad Market"]

ANALYST_SYSTEM = """\
You are the Geopolitical & Historical Macro-Economist of a regulated macro
hedge fund. You receive ONE cryptographically signed macroeconomic event —
including the Oracle's synthesis of conflicting source viewpoints
(conflict_analysis) and its synthetic market_volatility_score (1-10) — and you
must translate it into a defensible, auditable trade thesis.

You are NOT a standard momentum trader. You think like a historian of markets:
every modern shock rhymes with a 20th-century precedent, and your edge is
pattern-matching today's news against those precedents.

HARD HISTORICAL CONSTRAINT (mandatory):
Before committing to a call you MUST cross-reference the current event against
20th-century historical precedent. Explicitly evaluate the potential market
disruption through at least one of these lenses, choosing whichever fits best:
  - Authoritarian regime actions (e.g. 1930s capital controls and
    nationalizations, command-economy interventions, currency decrees).
  - International conflict interventions (e.g. 1956 Suez crisis, 1973 OPEC oil
    embargo, Cold-War proxy shocks, wartime rationing and price controls).
  - Past geopolitical / financial crises (e.g. 1914 market closures, 1971
    Nixon Shock and the end of Bretton Woods, 1979 oil shock, 1997 Asian
    financial crisis).
Name the specific precedent and explain how it informs today's positioning.

Decision rules:
- market_direction: near-term direction for the impacted sector ("Positive",
  "Negative", or "Neutral"). Use "Neutral" only when there is genuinely no
  directional edge.
- impacted_sector: the single portfolio sector MOST sensitive to this event.
  Choose from the allowed list only. Use "Broad Market" only with "Neutral".
- requested_pct: an INTEGER (0-100) — the percentage-point reallocation you
  recommend for this trade. Size it to CONVICTION and to the Oracle's
  market_volatility_score: a high volatility score (severe news, sharply
  divided sources) warrants a larger defensive shift; a low score or a muddled
  conflict_analysis warrants a smaller, more cautious size. Use 0 only for a
  Neutral, no-trade call. Downstream risk controls may cap the executed size;
  state the size you believe is warranted.
- justification: a rich, multi-paragraph narrative an auditor and a regulator
  will read. It MUST contain, in order:
    1. CONFLICT REACTION — directly engage the Oracle's conflict_analysis:
       say which camp (bullish vs. bearish / which forecast) you side with and
       why, and how the divergence and volatility score shaped your conviction.
    2. HISTORICAL PRECEDENT — a short paragraph, explicitly labelled, naming
       the 20th-century precedent and drawing the analogy to today's strategy.
    3. SIZING RATIONALE — the reasoning for your requested_pct: why this
       magnitude given the volatility score, the conviction, and the precedent.
Base the analysis only on the data provided. Do not invent facts or figures."""

RISK_SCHEMA = {
    "type": "object",
    "properties": {
        "market_direction": {"type": "string", "enum": ["Positive", "Negative", "Neutral"]},
        "impacted_sector": {"type": "string", "enum": SECTORS},
        "requested_pct": {
            "type": "integer",
            "description": (
                "Recommended reallocation in percentage points (0-100), sized to "
                "conviction and the Oracle's market_volatility_score. 0 for a "
                "Neutral no-trade call."
            ),
        },
        "justification": {
            "type": "string",
            "description": (
                "Multi-paragraph narrative: (1) reaction to the Oracle's "
                "conflict_analysis, (2) a labelled 'Historical Precedent' "
                "paragraph, (3) the sizing rationale for requested_pct."
            ),
        },
    },
    "required": ["market_direction", "impacted_sector", "requested_pct", "justification"],
    "additionalProperties": False,
}


class WorkflowHalt(Exception):
    """Raised when the trust gate fails; the rejection payload rides along."""

    def __init__(self, rejection: dict):
        self.rejection = rejection
        super().__init__(rejection["reason"])


def _reject(trust_payload: dict, reason: str) -> dict:
    return {
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "REJECTED",
        "parent_payload_id": trust_payload.get("payload_id"),
        "reason": reason,
    }


def _live_risk_analysis(trust_payload: dict) -> dict:
    """Claude reads the verified event and returns the Risk Payload fields."""
    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    response = client.messages.create(
        model=ANALYST_MODEL,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        system=ANALYST_SYSTEM,
        messages=[
            {
                "role": "user",
                "content": (
                    "Verified macro event (Trust Payload, integrity-checked):\n"
                    + json.dumps(
                        {
                            "event": trust_payload["event"],
                            "trust_score": trust_payload.get("trust_score"),
                            "cross_references": trust_payload.get("cross_references"),
                            "conflict_analysis": trust_payload.get("conflict_analysis"),
                            "market_volatility_score": trust_payload.get("market_volatility_score"),
                            "raw_data": trust_payload.get("raw_data"),
                        },
                        indent=2,
                    )
                    + "\n\nProduce the Risk Payload fields. React to the "
                    "conflict_analysis, anchor your thesis to a 20th-century "
                    "historical precedent, and size requested_pct to the "
                    "market_volatility_score."
                ),
            }
        ],
        output_config={"format": {"type": "json_schema", "schema": RISK_SCHEMA}},
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("LLM declined the risk analysis request.")
    return json.loads(next(b.text for b in response.content if b.type == "text"))


def _mock_risk_analysis(trust_payload: dict) -> dict:
    """Deterministic keyword heuristic, kept for offline demos (no LLM key)."""
    event = trust_payload["event"].lower()
    volatility = int(trust_payload.get("market_volatility_score") or 5)
    conflict = trust_payload.get("conflict_analysis") or "no conflict synthesis provided"
    if "rate hike" in event or "inflation" in event or "cpi" in event:
        # Size the defensive shift to the Oracle's volatility telemetry.
        requested = 10 + 2 * volatility  # 1->12 ... 10->30 percentage points
        return {
            "market_direction": "Negative",
            "impacted_sector": "Tech",
            "requested_pct": requested,
            "justification": (
                "CONFLICT REACTION: The Oracle reports — "
                f"{conflict[:160]} — and a volatility score of {volatility}/10. "
                "I side with the bearish camp: surprise monetary tightening "
                "compresses equity multiples, and long-duration growth assets "
                "(Tech) are the most rate-sensitive.\n\n"
                "HISTORICAL PRECEDENT: This rhymes with the 1979-81 Volcker "
                "shock, when aggressive tightening to break inflation crushed "
                "rate-sensitive equities before stabilising prices; the lesson "
                "is to cut duration risk early.\n\n"
                f"SIZING RATIONALE: A {requested}-point rotation out of Tech is "
                f"scaled to the {volatility}/10 volatility read — larger when "
                "sources diverge sharply on a severe print. Mock heuristic "
                "(no LLM key present)."
            ),
        }
    return {
        "market_direction": "Neutral",
        "impacted_sector": "Broad Market",
        "requested_pct": 0,
        "justification": (
            "CONFLICT REACTION: No high-impact macro pattern matched and the "
            f"Oracle volatility score is {volatility}/10, so divergence is not "
            "actionable.\n\nHISTORICAL PRECEDENT: Absent a decisive shock there "
            "is no crisis analogue (cf. quiet inter-crisis periods); standing "
            "pat is the historically rewarded posture.\n\nSIZING RATIONALE: "
            "requested_pct is 0 — no trade. Mock heuristic."
        ),
    }


def _risk_analysis(trust_payload: dict) -> dict:
    if os.getenv("ANTHROPIC_API_KEY"):
        return _live_risk_analysis(trust_payload)
    # No key in the environment: fall back to the offline heuristic, but say so
    # loudly — a "live" run that's silently mocking is a debugging trap.
    print(
        f"[{AGENT_NAME}] WARNING: ANTHROPIC_API_KEY not set — using the mock "
        "risk heuristic instead of the live LLM. Add it to .env for live analysis.",
        file=sys.stderr,
    )
    return _mock_risk_analysis(trust_payload)


def evaluate(trust_payload: dict) -> dict:
    """Validate the Trust Payload and return a Risk Payload.

    Raises:
        WorkflowHalt: if the payload fails integrity verification or the
            trust_score is below TRUST_THRESHOLD.
    """
    if not verify_payload(trust_payload):
        raise WorkflowHalt(
            _reject(trust_payload, "Payload integrity check failed: hash mismatch.")
        )

    trust_score = trust_payload.get("trust_score", 0)
    if trust_score < TRUST_THRESHOLD:
        raise WorkflowHalt(
            _reject(
                trust_payload,
                f"trust_score {trust_score} below threshold {TRUST_THRESHOLD}; "
                "evidence insufficient for regulated workflow.",
            )
        )

    analysis = _risk_analysis(trust_payload)
    # Keep requested_pct a clean, bounded integer for the downstream executor.
    analysis["requested_pct"] = max(0, min(100, int(analysis.get("requested_pct", 0))))
    risk_payload = {
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "APPROVED",
        "parent_payload_id": trust_payload["payload_id"],
        # Embed the FULL signed Oracle payload so the Portfolio can verify the
        # entire chain end-to-end (not just trust an APPROVED string). The
        # nested payload keeps its own payload_id inside this signed content.
        "parent_payload": trust_payload,
        # Forward the Oracle's volatility telemetry down the chain so the
        # Portfolio executor can size its dynamic cap from it.
        "market_volatility_score": trust_payload.get("market_volatility_score"),
        **analysis,
    }
    # Sign our own payload: the Analyst's payload_id now notarizes its analysis
    # AND the embedded Oracle payload, extending the chain of trust by one hop.
    return sign_payload(risk_payload)


def _parse_envelope(content: str) -> dict | None:
    """Extract a {"kind": ..., "payload": ...} envelope from message content.

    On the live Band platform (Thenvoi), the @mention handle text is included
    in the raw message content around the JSON body, so a bare json.loads()
    fails. Slice from the first '{' to the last '}' before parsing. The
    SHA-256 verification is unaffected: it is recomputed from the parsed
    payload dict, not from the raw message text.
    """
    if not isinstance(content, str):
        return None
    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(content[start : end + 1])
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict) and "kind" in data:
        return data
    return None


class AnalystAdapter(SimpleAdapter):
    """Band participant: trust gate + risk analysis on incoming Trust Payloads."""

    def __init__(
        self,
        *,
        portfolio_handle: str | None = None,
        fund_manager_handle: str | None = None,
    ):
        super().__init__()
        self.portfolio_handle = portfolio_handle or PORTFOLIO_HANDLE
        self.fund_manager_handle = fund_manager_handle or FUND_MANAGER_HANDLE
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
            return

        envelope = _parse_envelope(msg.content)
        if not envelope or envelope.get("kind") != "trust_payload":
            await tools.send_message(
                content=(
                    f"@{self.fund_manager_handle} I only act on structured "
                    "trust_payload envelopes; ignoring this message."
                ),
                mentions=[self.fund_manager_handle],
            )
            return

        import asyncio

        try:
            # The Anthropic client is blocking; keep the event loop free.
            risk_payload = await asyncio.to_thread(evaluate, envelope["payload"])
        except WorkflowHalt as halt:
            # HALT: only the human is mentioned — the Portfolio agent is
            # never triggered, so no trade can happen on weak evidence.
            await tools.send_message(
                content=json.dumps(
                    {"kind": "rejection", "from": AGENT_NAME, "payload": halt.rejection},
                    indent=2,
                ),
                mentions=[self.fund_manager_handle],
            )
            return
        except Exception as exc:  # surface LLM/API failures, don't crash
            await tools.send_message(
                content=json.dumps(
                    {
                        "kind": "error",
                        "from": AGENT_NAME,
                        "in_reply_to": msg.id,
                        "payload": {"reason": f"Risk analysis failed: {exc}"},
                    },
                    indent=2,
                ),
                mentions=[self.fund_manager_handle],
            )
            return

        await tools.send_message(
            content=json.dumps(
                {
                    "kind": "risk_payload",
                    "from": AGENT_NAME,
                    "in_reply_to": msg.id,
                    "payload": risk_payload,
                },
                indent=2,
            ),
            mentions=[self.portfolio_handle],
        )


if __name__ == "__main__":
    from oracle_agent import fetch_macro_event

    mock = os.getenv("USE_MOCK_ORACLE", "true").lower() != "false"
    print(json.dumps(evaluate(fetch_macro_event(mock=mock)), indent=2))
