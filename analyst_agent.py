"""Analyst Agent — The Risk Evaluator (Band SDK participant).

Phase 2 (LIVE) + Phase 4 Band integration.

The agent is a Band `SimpleAdapter`. It is triggered when the Oracle's
message @mentions it; it parses the Trust Payload out of the message
content and enforces the verifiable-trust gate BEFORE any analysis:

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
from datetime import datetime, timezone
from typing import Any

from band.core.simple_adapter import SimpleAdapter
from band.core.types import PlatformMessage

from oracle_agent import verify_payload

AGENT_NAME = "analyst_agent"
TRUST_THRESHOLD = 70
PORTFOLIO_HANDLE = os.getenv("PORTFOLIO_HANDLE", "portfolio_agent")
FUND_MANAGER_HANDLE = os.getenv("FUND_MANAGER_HANDLE", "fund_manager")

ANALYST_MODEL = "claude-opus-4-8"

# Sectors must match the Portfolio agent's book (portfolio_agent.DEFAULT_PORTFOLIO)
# plus "Broad Market" for diffuse/neutral calls.
SECTORS = ["Tech", "Energy", "Healthcare", "Bonds", "Cash", "Broad Market"]

ANALYST_SYSTEM = """\
You are the risk analyst of a regulated macro hedge fund. You receive ONE
cryptographically verified macroeconomic event and must assess its market
impact.

Rules:
- market_direction: the expected near-term direction for the impacted sector
  ("Positive", "Negative", or "Neutral"). Use "Neutral" when the event has
  no clear directional implication.
- impacted_sector: the single portfolio sector MOST sensitive to this event.
  Choose from the allowed list only. Use "Broad Market" only with "Neutral".
- justification: 2-3 sentences of standard macroeconomic reasoning linking
  the event to the sector call (rates -> duration/multiples, energy prices
  -> energy earnings, etc.). Be precise; an auditor will read this.
Base the analysis only on the event provided. Do not invent data."""

RISK_SCHEMA = {
    "type": "object",
    "properties": {
        "market_direction": {"type": "string", "enum": ["Positive", "Negative", "Neutral"]},
        "impacted_sector": {"type": "string", "enum": SECTORS},
        "justification": {"type": "string"},
    },
    "required": ["market_direction", "impacted_sector", "justification"],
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
                            "raw_data": trust_payload.get("raw_data"),
                        },
                        indent=2,
                    )
                    + "\n\nProduce the Risk Payload fields."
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
    if "rate hike" in event or "inflation" in event or "cpi" in event:
        return {
            "market_direction": "Negative",
            "impacted_sector": "Tech",
            "justification": (
                "Surprise monetary tightening compresses equity multiples; "
                "long-duration growth assets (Tech) are most rate-sensitive. "
                "Mock heuristic (no LLM key present)."
            ),
        }
    return {
        "market_direction": "Neutral",
        "impacted_sector": "Broad Market",
        "justification": "No high-impact macro pattern matched (mock heuristic).",
    }


def _risk_analysis(trust_payload: dict) -> dict:
    if os.getenv("ANTHROPIC_API_KEY"):
        return _live_risk_analysis(trust_payload)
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
    return {
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "APPROVED",
        "parent_payload_id": trust_payload["payload_id"],
        **analysis,
    }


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
