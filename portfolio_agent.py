"""Portfolio Agent — The Executor (Band SDK participant).

Phase 3 logic + Phase 4 Band integration.

The agent is a Band `SimpleAdapter`, triggered only when the Analyst's
APPROVED Risk Payload @mentions it. It rebalances the simulated portfolio
(max 20 percentage points per transaction) and posts the final Execution
Log to the room, mentioning the human fund manager. The log references the
entire chain of trust (Oracle payload_id -> Analyst risk payload -> trade).

Portfolio state lives on the adapter instance across messages — this is
the agent's coordinated state for the Band session.
"""

import json
import os
from datetime import datetime, timezone
from typing import Any

from band.core.simple_adapter import SimpleAdapter
from band.core.types import PlatformMessage

AGENT_NAME = "portfolio_agent"
MAX_CHANGE_PCT = 20  # hard limit per transaction, in percentage points
FUND_MANAGER_HANDLE = os.getenv("FUND_MANAGER_HANDLE", "fund_manager")

# Latest execution log, persisted for the Axiom Terminal frontend (Next.js).
# Anchored to this file's directory so it lands in the project root no matter
# which working directory the live agent process was started from.
AXIOM_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axiom_state.json")


def _save_axiom_state(envelope: dict) -> None:
    """Overwrite axiom_state.json with the latest execution_log envelope.

    Written atomically (temp file + os.replace) so a frontend polling the
    file never reads a half-written JSON document. A disk failure must not
    break the Band workflow, so errors are reported but swallowed.
    """
    try:
        tmp_path = AXIOM_STATE_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(envelope, f, indent=2)
        os.replace(tmp_path, AXIOM_STATE_FILE)
    except OSError as exc:
        print(f"[{AGENT_NAME}] WARNING: could not write {AXIOM_STATE_FILE}: {exc}")

# Simulated starting allocation (percent of AUM).
DEFAULT_PORTFOLIO = {
    "Tech": 40,
    "Energy": 20,
    "Healthcare": 15,
    "Bonds": 15,
    "Cash": 10,
}


def _proposed_shift(risk_payload: dict, portfolio: dict) -> tuple[str, str, int]:
    """Derive (from_sector, to_sector, requested_pct) from the Risk Payload.

    Mock policy: on a Negative call against a sector, rotate out of that
    sector into Cash; on Positive, rotate Cash into the sector. The requested
    size intentionally exceeds the cap sometimes so the 20% guardrail is
    exercised in the demo.
    """
    sector = risk_payload["impacted_sector"]
    direction = risk_payload["market_direction"]
    if sector not in portfolio:
        sector = "Tech"  # fallback for mock sectors not in the book
    if direction == "Negative":
        return sector, "Cash", 25  # deliberately above cap to show clamping
    if direction == "Positive":
        return "Cash", sector, 10
    return sector, sector, 0  # Neutral: no trade


def execute_rebalance(risk_payload: dict, portfolio: dict | None = None) -> dict:
    """Apply a capped rebalance and return the Execution Log.

    The log references the full chain of trust so an auditor can walk from
    the executed trade back to the Oracle's original evidence.
    """
    portfolio = dict(portfolio or DEFAULT_PORTFOLIO)

    if risk_payload.get("status") != "APPROVED":
        return {
            "agent": AGENT_NAME,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "NO_ACTION",
            "reason": "Risk Payload not APPROVED; refusing to trade.",
            "chain_of_trust": {
                "analyst_status": risk_payload.get("status"),
                "oracle_payload_id": risk_payload.get("parent_payload_id"),
            },
            "portfolio": portfolio,
        }

    from_sector, to_sector, requested = _proposed_shift(risk_payload, portfolio)
    capped = min(requested, MAX_CHANGE_PCT)
    # Can't move more than the source sector holds.
    applied = min(capped, portfolio[from_sector]) if from_sector != to_sector else 0

    before = dict(portfolio)
    if applied > 0:
        portfolio[from_sector] -= applied
        portfolio[to_sector] += applied

    return {
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "EXECUTED" if applied > 0 else "NO_TRADE",
        "transaction": {
            "from_sector": from_sector,
            "to_sector": to_sector,
            "requested_pct": requested,
            "applied_pct": applied,
            "cap_pct": MAX_CHANGE_PCT,
            "capped": requested > applied,
        },
        "portfolio_before": before,
        "portfolio_after": portfolio,
        "chain_of_trust": {
            "oracle_payload_id": risk_payload.get("parent_payload_id"),
            "analyst_agent": risk_payload.get("agent"),
            "analyst_timestamp": risk_payload.get("timestamp"),
            "analyst_justification": risk_payload.get("justification"),
        },
    }


def _parse_envelope(content: str) -> dict | None:
    """Extract the JSON envelope, tolerating Band's @mention text around it.

    The live platform includes mention handles in the raw content, so slice
    from the first '{' to the last '}' before parsing.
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


class PortfolioAdapter(SimpleAdapter):
    """Band participant: executes capped rebalances on APPROVED Risk Payloads."""

    def __init__(self, *, fund_manager_handle: str | None = None):
        super().__init__()
        self.fund_manager_handle = fund_manager_handle or FUND_MANAGER_HANDLE
        self.agent_name = AGENT_NAME
        # Session state: the book persists across messages in the room.
        self.portfolio = dict(DEFAULT_PORTFOLIO)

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
        if not envelope or envelope.get("kind") != "risk_payload":
            await tools.send_message(
                content=(
                    f"@{self.fund_manager_handle} I only trade on structured "
                    "risk_payload envelopes from the Analyst; ignoring this message."
                ),
                mentions=[self.fund_manager_handle],
            )
            return

        execution_log = execute_rebalance(envelope["payload"], self.portfolio)
        if "portfolio_after" in execution_log:
            self.portfolio = dict(execution_log["portfolio_after"])

        log_envelope = {
            "kind": "execution_log",
            "from": AGENT_NAME,
            "in_reply_to": msg.id,
            "payload": execution_log,
        }
        await tools.send_message(
            content=json.dumps(log_envelope, indent=2),
            mentions=[self.fund_manager_handle],
        )

        # Persist the exact same JSON for the Axiom Terminal frontend.
        _save_axiom_state(log_envelope)


if __name__ == "__main__":
    from oracle_agent import fetch_macro_event
    from analyst_agent import evaluate

    log = execute_rebalance(evaluate(fetch_macro_event(mock=True)))
    print(json.dumps(log, indent=2))
