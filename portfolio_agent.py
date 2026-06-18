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

from trust import sign_payload, verify_payload, append_ledger, read_ledger

AGENT_NAME = "portfolio_agent"
TRUST_THRESHOLD = 70  # mirrors the Analyst gate; re-checked here as defense-in-depth

# Phase 2 risk engine: a volatility-aware "dynamic cap" replaces the old static
# per-transaction limit. The cap is chosen from the Oracle's
# market_volatility_score (carried through the chain in the Analyst payload):
#   volatility >= HIGH  -> DEFENSIVE_CAP (throttle hard in a panic)
#   volatility <= LOW   -> AGGRESSIVE_CAP (lean in when markets are calm)
#   otherwise           -> DEFAULT_CAP
DEFENSIVE_CAP_PCT = 15
DEFAULT_CAP_PCT = 20
AGGRESSIVE_CAP_PCT = 25
HIGH_VOLATILITY = 8
LOW_VOLATILITY = 3
DEFAULT_VOLATILITY = 5  # used when the score is missing from the chain

MIN_SECTOR_PCT = 5   # diversification floor: a sold sector may not drop below this
FUND_MANAGER_HANDLE = os.getenv("FUND_MANAGER_HANDLE", "fund_manager")


def _dynamic_cap(volatility_score: int) -> int:
    """Pick the per-transaction cap from the market_volatility_score (1-10)."""
    if volatility_score >= HIGH_VOLATILITY:
        return DEFENSIVE_CAP_PCT
    if volatility_score <= LOW_VOLATILITY:
        return AGGRESSIVE_CAP_PCT
    return DEFAULT_CAP_PCT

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


def _load_portfolio_from_ledger() -> dict:
    """Restore the book from the last executed trade in the audit ledger.

    Without this, the agent silently resets to DEFAULT_PORTFOLIO on every
    process restart while the dashboard still shows the post-trade book — a
    durability gap. We replay the most recent ledger entry that carries a
    `portfolio_after`. Any failure falls back to the default starting book.
    """
    try:
        for record in reversed(read_ledger()):
            payload = record.get("entry", {}).get("payload", {})
            book = payload.get("portfolio_after")
            if isinstance(book, dict) and book:
                return dict(book)
    except (OSError, ValueError, KeyError) as exc:
        print(f"[{AGENT_NAME}] WARNING: could not restore portfolio from ledger: {exc}")
    return dict(DEFAULT_PORTFOLIO)


def _trade_route(risk_payload: dict, portfolio: dict) -> tuple[str, str]:
    """Derive only the (from_sector, to_sector) route from the Risk Payload.

    Direction sets the rotation: a Negative call rotates OUT of the impacted
    sector into Cash; a Positive call rotates Cash INTO the sector; Neutral is
    a no-op (from == to). The trade SIZE is no longer hardcoded here — it comes
    from the Analyst's requested_pct (see execute_rebalance).
    """
    sector = risk_payload["impacted_sector"]
    direction = risk_payload["market_direction"]
    if sector not in portfolio:
        sector = "Tech"  # fallback for sectors not in the book (e.g. Broad Market)
    if direction == "Negative":
        return sector, "Cash"
    if direction == "Positive":
        return "Cash", sector
    return sector, sector  # Neutral: no trade


def verify_chain(risk_payload: dict) -> tuple[bool, str]:
    """Independently verify the FULL Oracle -> Analyst chain before trading.

    The executor no longer trusts a bare ``"status": "APPROVED"`` string. It
    re-derives every signature from the payload content it received:

      1. The Analyst's own signature (`payload_id`) must verify.
      2. The embedded `parent_payload` (the full signed Oracle payload) must
         verify on its own.
      3. The linkage must hold: the Oracle payload the Analyst *referenced*
         (`parent_payload_id`) must be the one it *embedded*.
      4. Defense-in-depth: the Oracle's `trust_score` must still clear the gate.

    Returns (ok, reason). Any failure means the Portfolio must refuse to trade.
    """
    if not verify_payload(risk_payload):
        return False, "Analyst payload signature invalid (risk_payload tampered)."
    parent = risk_payload.get("parent_payload")
    if not isinstance(parent, dict):
        return False, "No embedded Oracle payload; chain cannot be verified."
    if not verify_payload(parent):
        return False, "Oracle payload signature invalid (trust_payload tampered)."
    if parent.get("payload_id") != risk_payload.get("parent_payload_id"):
        return False, "Chain linkage broken: referenced Oracle id != embedded Oracle id."
    score = parent.get("trust_score", 0)
    if score < TRUST_THRESHOLD:
        return False, f"Oracle trust_score {score} below threshold {TRUST_THRESHOLD}."
    return True, "Full chain verified: Oracle and Analyst signatures intact and linked."


# Fields the executor reads via hard key access when it actually trades.
# verify_chain proves the payload's *integrity*; this list backs the
# *usability* check below so a validly-signed-but-malformed APPROVED payload
# can't reach execute_rebalance and crash it.
REQUIRED_TRADE_KEYS = ("impacted_sector", "market_direction")


def _is_int_like(value: Any) -> bool:
    """True if ``int(value)`` would succeed (handles str/float/None safely)."""
    try:
        int(value)
        return True
    except (TypeError, ValueError):
        return False


def _validate_risk_payload(risk_payload: dict) -> tuple[bool, str]:
    """Confirm an APPROVED Risk Payload carries the fields the executor needs.

    A payload can pass verify_chain (signature intact) yet still be unusable —
    an LLM hiccup, schema drift, or a forgery hand-crafted over the signing
    code. This is the usability gate that complements the integrity gate.
    Non-APPROVED payloads need no trade fields; execute_rebalance halts on
    them safely, so they validate trivially.
    """
    if not isinstance(risk_payload, dict):
        return False, "Risk Payload is not a JSON object."
    if risk_payload.get("status") != "APPROVED":
        return True, "Non-APPROVED payload; no trade fields required."
    for key in REQUIRED_TRADE_KEYS:
        value = risk_payload.get(key)
        if not isinstance(value, str) or not value.strip():
            return False, f"APPROVED payload missing or invalid '{key}'."
    if not _is_int_like(risk_payload.get("requested_pct", 0)):
        return False, "APPROVED payload has non-numeric 'requested_pct'."
    vol = risk_payload.get("market_volatility_score")
    if vol is not None and not _is_int_like(vol):
        return False, "APPROVED payload has non-numeric 'market_volatility_score'."
    return True, "Risk Payload structurally valid."


def _refusal_log(
    status: str, reason: str, risk_payload: dict, portfolio: dict, *, verified: bool
) -> dict:
    """Build a SIGNED, no-trade envelope for the frontend + audit ledger.

    Used for every runtime outcome where no trade executes: a broken chain
    (CHAIN_REJECTED) or a structurally malformed payload (NO_ACTION). Mirrors
    the EXECUTED log minus the transaction so the dashboard's rejection panel
    renders gracefully instead of the process crashing.
    """
    rp = risk_payload if isinstance(risk_payload, dict) else {}
    return sign_payload({
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "reason": reason,
        "chain_of_trust": {
            "oracle_payload_id": rp.get("parent_payload_id"),
            "analyst_payload_id": rp.get("payload_id"),
            "verified": verified,
        },
        "portfolio": portfolio,
    })


def execute_rebalance(
    risk_payload: dict, portfolio: dict | None = None, *, verified: bool = False
) -> dict:
    """Apply a capped rebalance and return the SIGNED Execution Log.

    The log references the full chain of trust so an auditor can walk from
    the executed trade back to the Oracle's original evidence, and the log is
    itself signed (its `payload_id` is the Portfolio's signature — the third
    and final hop of the chain). `verified` records whether the caller
    independently confirmed the upstream chain via `verify_chain`.
    """
    portfolio = dict(portfolio or DEFAULT_PORTFOLIO)

    if risk_payload.get("status") != "APPROVED":
        return sign_payload({
            "agent": AGENT_NAME,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "NO_ACTION",
            "reason": "Risk Payload not APPROVED; refusing to trade.",
            "chain_of_trust": {
                "analyst_status": risk_payload.get("status"),
                "oracle_payload_id": risk_payload.get("parent_payload_id"),
                "verified": verified,
            },
            "portfolio": portfolio,
        })

    # The Analyst now sizes the trade; we no longer hardcode it. The Oracle's
    # market_volatility_score rides through the chain in the Analyst payload.
    from_sector, to_sector = _trade_route(risk_payload, portfolio)
    requested = max(0, int(risk_payload.get("requested_pct", 0)))
    raw_volatility = risk_payload.get("market_volatility_score")
    volatility = int(raw_volatility) if raw_volatility is not None else DEFAULT_VOLATILITY

    # 1) Volatility-aware dynamic cap.
    cap = _dynamic_cap(volatility)
    after_cap = min(requested, cap)
    volatility_capped = after_cap < requested  # the dynamic cap throttled the size

    # 2) Diversification floor: never sell the source sector below MIN_SECTOR_PCT.
    if from_sector != to_sector:
        sellable = max(0, portfolio[from_sector] - MIN_SECTOR_PCT)
        applied = min(after_cap, sellable)
        # The floor bound the trade if it cut the sale below what the source
        # holdings alone (after the cap) would otherwise have allowed.
        floor_protected = applied < min(after_cap, portfolio[from_sector])
    else:
        applied = 0  # Neutral / same-sector: no trade
        floor_protected = False

    before = dict(portfolio)
    if applied > 0:
        portfolio[from_sector] -= applied
        portfolio[to_sector] += applied

    return sign_payload({
        "agent": AGENT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "EXECUTED" if applied > 0 else "NO_TRADE",
        "transaction": {
            "from_sector": from_sector,
            "to_sector": to_sector,
            "requested_pct": requested,
            "applied_pct": applied,
            "market_volatility_score": volatility,
            "dynamic_cap_pct": cap,
            "floor_pct": MIN_SECTOR_PCT,
            "capped": requested > applied,
            "volatility_capped": volatility_capped,
            "floor_protected": floor_protected,
        },
        "portfolio_before": before,
        "portfolio_after": portfolio,
        "chain_of_trust": {
            "oracle_payload_id": risk_payload.get("parent_payload_id"),
            "analyst_payload_id": risk_payload.get("payload_id"),
            "analyst_agent": risk_payload.get("agent"),
            "analyst_timestamp": risk_payload.get("timestamp"),
            "analyst_justification": risk_payload.get("justification"),
            # End-to-end chain independently re-verified by this executor.
            # The Portfolio's own signature is this log's top-level payload_id.
            "verified": verified,
        },
    })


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
        # Session state: the book persists across messages in the room and,
        # via the append-only ledger, across process restarts.
        self.portfolio = _load_portfolio_from_ledger()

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

        risk_payload = envelope.get("payload")

        if not isinstance(risk_payload, dict):
            # A well-formed envelope whose payload isn't a JSON object — there is
            # no chain to verify and nothing to trade on.
            execution_log = _refusal_log(
                "NO_ACTION",
                "Malformed envelope: 'payload' is missing or not a JSON object.",
                {}, self.portfolio, verified=False,
            )
        else:
            # Gate 1 — integrity: independently verify the FULL chain of trust
            # before any trade. A broken signature or linkage means we refuse to
            # act — the same structural-halt posture the Analyst uses.
            ok, reason = verify_chain(risk_payload)
            if not ok:
                execution_log = _refusal_log(
                    "CHAIN_REJECTED", f"Chain verification failed: {reason}",
                    risk_payload, self.portfolio, verified=False,
                )
            else:
                # Gate 2 — usability: a validly-signed payload can still be
                # structurally malformed. Validate the fields the executor reads
                # by hard key access, then run it inside a crash-insurance
                # try/except so no malformed input can take down the process.
                valid, vreason = _validate_risk_payload(risk_payload)
                if not valid:
                    execution_log = _refusal_log(
                        "NO_ACTION", f"Risk Payload rejected: {vreason}",
                        risk_payload, self.portfolio, verified=True,
                    )
                else:
                    try:
                        execution_log = execute_rebalance(
                            risk_payload, self.portfolio, verified=True
                        )
                    except (KeyError, ValueError, TypeError) as exc:
                        execution_log = _refusal_log(
                            "NO_ACTION",
                            f"Executor aborted on malformed payload: "
                            f"{type(exc).__name__}: {exc}",
                            risk_payload, self.portfolio, verified=True,
                        )

        # Only a successful rebalance produces a new book; refusals leave it as-is.
        if isinstance(execution_log.get("portfolio_after"), dict):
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

        # Persist the latest snapshot for the frontend, AND append an immutable,
        # hash-chained record to the audit ledger (history is never overwritten).
        _save_axiom_state(log_envelope)
        try:
            append_ledger(log_envelope)
        except OSError as exc:
            print(f"[{AGENT_NAME}] WARNING: could not append to audit ledger: {exc}")


if __name__ == "__main__":
    from oracle_agent import fetch_macro_event
    from analyst_agent import evaluate

    risk = evaluate(fetch_macro_event(mock=True))
    ok, reason = verify_chain(risk)
    print(f"chain verification: {ok} — {reason}")
    log = execute_rebalance(risk, verified=ok) if ok else {"status": "CHAIN_REJECTED", "reason": reason}
    print(json.dumps(log, indent=2))
