"""Portfolio Agent — The Executor (Band SDK participant).

Phase 3 logic + Phase 4 Band integration.

The agent is a Band `SimpleAdapter`, triggered only when the Analyst's
APPROVED Risk Payload @mentions it. It rebalances the simulated portfolio
(bounded by a volatility-aware dynamic cap, a diversification floor, and a
cumulative per-session exposure cap) and posts the final Execution Log to the
room, mentioning the human fund manager. Material trades are held for a
pre-trade human sign-off before the book moves. The log references the entire
chain of trust (Oracle payload_id -> Analyst risk payload -> trade).

Portfolio state lives on the adapter instance across messages — this is
the agent's coordinated state for the Band session.
"""

import json
import os
from datetime import datetime, timezone
from typing import Any

# Load .env so this module works when run directly (e.g. `python portfolio_agent.py`),
# not just when launched via main.py. Idempotent; does not override set vars.
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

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

# Pre-trade human approval gate: a reallocation at or above this size is held
# as PENDING_APPROVAL and only executes after the fund manager signs off. This
# makes the human a *gate*, not a bystander notified after the fact.
APPROVAL_THRESHOLD_PCT = int(os.getenv("APPROVAL_THRESHOLD_PCT", "10"))

# Cumulative per-session exposure cap: the total reallocation (in percentage
# points) the agent may apply across the whole session. Bounds the "ratcheting"
# attack where many individually-capped trades compound to an unbounded shift.
SESSION_EXPOSURE_CAP_PCT = int(os.getenv("SESSION_EXPOSURE_CAP_PCT", "40"))

FUND_MANAGER_HANDLE = os.getenv("FUND_MANAGER_HANDLE", "fund_manager")

# Humans authorized to sign off on trades with a plain-text "approve"/"reject".
# The live Band fund manager logs in as `borahhs2007`, but the web UI delivers
# the *display name* "Bora Sezer" as the message sender — so recognize both,
# alongside the configured FUND_MANAGER_HANDLE. Add more via a comma-separated
# AUTHORIZED_APPROVERS env var. Compared after normalization (see `_norm_handle`),
# so a leading "@", different casing, or surrounding whitespace still matches.
DEFAULT_APPROVERS = ("fund_manager", "borahhs2007", "Bora Sezer")


def _norm_handle(handle: str | None) -> str:
    """Canonicalize a username for comparison: trim, drop leading '@', lowercase.

    The Band web UI delivers the sender as e.g. '@borahhs2007', or as the
    display name 'Bora Sezer' (with stray casing/whitespace); a raw '==' against
    the stored handle then fails. This normalization is what makes plain-text
    approvals recognize the real human. Internal whitespace is collapsed to a
    single space so a display name like "Bora   Sezer" still matches "bora sezer".
    """
    return " ".join(str(handle or "").strip().lstrip("@").split()).lower()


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


def _restore_state_from_ledger() -> tuple[dict, int]:
    """Restore (book, session_exposure_pct) from the last committed trade.

    Without this, the agent silently resets to DEFAULT_PORTFOLIO and zero
    cumulative exposure on every process restart while the dashboard still
    shows the post-trade book — a durability gap. We replay the most recent
    ledger entry that carries a `portfolio_after` (only committed trades do)
    and recover the running session exposure persisted alongside it. Any
    failure falls back to the default starting book and zero exposure.
    """
    try:
        for record in reversed(read_ledger()):
            payload = record.get("entry", {}).get("payload", {})
            book = payload.get("portfolio_after")
            if isinstance(book, dict) and book:
                tx = payload.get("transaction") or {}
                exposure = int(tx.get("session_exposure_pct", 0) or 0)
                return dict(book), exposure
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[{AGENT_NAME}] WARNING: could not restore state from ledger: {exc}")
    return dict(DEFAULT_PORTFOLIO), 0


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
    risk_payload: dict,
    portfolio: dict | None = None,
    *,
    verified: bool = False,
    session_remaining: int | None = None,
    session_exposure_pct: int = 0,
    approval: dict | None = None,
) -> dict:
    """Apply a bounded rebalance and return the SIGNED Execution Log.

    The trade size flows through an explicit sizing ladder so each guardrail
    composes cleanly: ``requested -> dynamic cap -> diversification floor ->
    session exposure budget``. `session_remaining` is how many percentage
    points may still be reallocated this session (None = unlimited, for the
    `__main__`/offline path); `session_exposure_pct` is the running total the
    cumulative cap is measured against. `approval`, when present, records the
    human sign-off in the chain of trust.

    The log references the full chain of trust so an auditor can walk from the
    executed trade back to the Oracle's original evidence, and the log is
    itself signed (its `payload_id` is the Portfolio's signature — the third
    and final hop of the chain). `verified` records whether the caller
    independently confirmed the upstream chain via `verify_chain`.
    """
    portfolio = dict(portfolio or DEFAULT_PORTFOLIO)
    budget = 10**9 if session_remaining is None else max(0, session_remaining)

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
    cap = _dynamic_cap(volatility)

    if from_sector == to_sector:
        # Neutral / same-sector: no rotation, so no guardrail can bind.
        applied = 0
        volatility_capped = floor_protected = exposure_capped = False
    else:
        # Sizing ladder — each step can only shrink the trade further:
        after_cap = min(requested, cap)                              # 1) volatility cap
        sellable = max(0, portfolio[from_sector] - MIN_SECTOR_PCT)   # 2) keep >= floor
        after_floor = min(after_cap, sellable)
        after_session = min(after_floor, budget)                     # 3) session budget
        applied = after_session
        volatility_capped = after_cap < requested
        floor_protected = after_floor < after_cap
        exposure_capped = after_session < after_floor

    before = dict(portfolio)
    if applied > 0:
        portfolio[from_sector] -= applied
        portfolio[to_sector] += applied

    chain_of_trust = {
        "oracle_payload_id": risk_payload.get("parent_payload_id"),
        "analyst_payload_id": risk_payload.get("payload_id"),
        "analyst_agent": risk_payload.get("agent"),
        "analyst_timestamp": risk_payload.get("timestamp"),
        "analyst_justification": risk_payload.get("justification"),
        # End-to-end chain independently re-verified by this executor.
        # The Portfolio's own signature is this log's top-level payload_id.
        "verified": verified,
    }
    if approval is not None:
        chain_of_trust["approval"] = approval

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
            "exposure_capped": exposure_capped,
            "session_exposure_pct": session_exposure_pct + applied,
            "session_cap_pct": SESSION_EXPOSURE_CAP_PCT,
        },
        "portfolio_before": before,
        "portfolio_after": portfolio,
        "chain_of_trust": chain_of_trust,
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


# Plain-language sign-off keywords. A fund manager in the Band web UI should be
# able to type "approve" (or "reject") instead of hand-crafting a JSON envelope.
# Reject words are checked first so "do not approve / reject" resolves to REJECT.
_REJECT_WORDS = ("reject", "rejected", "veto", "vetoed", "deny", "denied", "decline", "declined")
_APPROVE_WORDS = ("approve", "approved")


def _parse_text_decision(content: str) -> str | None:
    """Map a free-text human message to APPROVE / REJECT, or None if neither.

    Only used for messages from the human fund manager (never agent-to-agent),
    so it cannot loosen the strict JSON contract used between agents.
    """
    if not isinstance(content, str):
        return None
    text = content.lower()
    if any(w in text for w in _REJECT_WORDS):
        return "REJECT"
    if any(w in text for w in _APPROVE_WORDS):
        return "APPROVE"
    return None


class PortfolioAdapter(SimpleAdapter):
    """Band participant: executes capped rebalances on APPROVED Risk Payloads."""

    def __init__(self, *, fund_manager_handle: str | None = None):
        super().__init__()
        self.fund_manager_handle = fund_manager_handle or FUND_MANAGER_HANDLE
        self.agent_name = AGENT_NAME
        # Normalized set of handles allowed to sign off via plain text: the
        # configured manager, the known live handles, and any AUTHORIZED_APPROVERS.
        approvers = {self.fund_manager_handle, *DEFAULT_APPROVERS}
        approvers.update(os.getenv("AUTHORIZED_APPROVERS", "").split(","))
        self.fund_manager_handles = {_norm_handle(h) for h in approvers if _norm_handle(h)}
        # Session state: the book and cumulative exposure persist across messages
        # in the room and, via the append-only ledger, across process restarts.
        self.portfolio, self.session_exposure_pct = _restore_state_from_ledger()
        # Trades awaiting the fund manager's pre-trade sign-off, keyed by trade_id
        # (the proposed log's signature) -> the verified risk_payload to execute.
        self.pending_trades: dict[str, dict] = {}

    def _is_fund_manager(self, sender: str | None) -> bool:
        """True if `sender` is an authorized human approver (normalized match)."""
        return _norm_handle(sender) in self.fund_manager_handles

    def _session_remaining(self) -> int:
        """Percentage points still spendable under the cumulative session cap."""
        return max(0, SESSION_EXPOSURE_CAP_PCT - self.session_exposure_pct)

    def _gate(self, proposed: dict, risk_payload: dict) -> dict:
        """Hold a material trade for human sign-off; pass small ones straight through.

        `proposed` is a non-committing preview from execute_rebalance. If it
        would execute a reallocation >= APPROVAL_THRESHOLD_PCT, we DO NOT touch
        the book: we stash the verified risk_payload and emit PENDING_APPROVAL
        for the fund manager. Otherwise the preview is the final log and commits
        normally.
        """
        tx = proposed.get("transaction") or {}
        if proposed.get("status") == "EXECUTED" and tx.get("applied_pct", 0) >= APPROVAL_THRESHOLD_PCT:
            trade_id = proposed["payload_id"]
            self.pending_trades[trade_id] = risk_payload
            return sign_payload({
                "agent": AGENT_NAME,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "PENDING_APPROVAL",
                "trade_id": trade_id,
                "reason": (
                    f"Proposed reallocation {tx.get('applied_pct')}% "
                    f">= {APPROVAL_THRESHOLD_PCT}% materiality threshold; "
                    "awaiting fund_manager sign-off before execution."
                ),
                "preview": tx,
                "chain_of_trust": {
                    "oracle_payload_id": risk_payload.get("parent_payload_id"),
                    "analyst_payload_id": risk_payload.get("payload_id"),
                    "analyst_justification": risk_payload.get("justification"),
                    "verified": True,
                    "approval": {"status": "PENDING", "trade_id": trade_id},
                },
                "portfolio": self.portfolio,
            })
        return proposed

    def _handle_approval(self, envelope: dict) -> dict:
        """Resolve a fund_manager APPROVE/REJECT for a pending trade."""
        payload = envelope.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        trade_id = payload.get("trade_id") or envelope.get("trade_id")
        decision = str(payload.get("status", "")).upper()
        risk_payload = self.pending_trades.pop(trade_id, None) if trade_id else None

        if risk_payload is None:
            return _refusal_log(
                "NO_ACTION",
                f"No pending trade for id {trade_id!r} (already resolved or unknown).",
                {}, self.portfolio, verified=False,
            )

        approval = {
            "by": self.fund_manager_handle,
            "trade_id": trade_id,
            "decided_at": datetime.now(timezone.utc).isoformat(),
        }

        if decision in ("REJECT", "REJECTED", "DENY", "VETO"):
            return sign_payload({
                "agent": AGENT_NAME,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "REJECTED_BY_HUMAN",
                "reason": f"Fund manager vetoed trade {trade_id}; no action taken.",
                "chain_of_trust": {
                    "oracle_payload_id": risk_payload.get("parent_payload_id"),
                    "analyst_payload_id": risk_payload.get("payload_id"),
                    "verified": True,
                    "approval": {**approval, "status": "REJECTED"},
                },
                "portfolio": self.portfolio,
            })

        # APPROVE (default for any non-reject decision): execute against the
        # current book, recording the human sign-off in the chain of trust.
        try:
            return execute_rebalance(
                risk_payload, self.portfolio, verified=True,
                session_remaining=self._session_remaining(),
                session_exposure_pct=self.session_exposure_pct,
                approval={**approval, "status": "APPROVED"},
            )
        except (KeyError, ValueError, TypeError) as exc:
            return _refusal_log(
                "NO_ACTION",
                f"Executor aborted on approved payload: {type(exc).__name__}: {exc}",
                risk_payload, self.portfolio, verified=True,
            )

    async def _handle_text_decision(
        self, decision: str, tools: Any, msg: PlatformMessage
    ) -> None:
        """Resolve a plain-language APPROVE/REJECT against the latest pending trade.

        Fund-manager UX: if there is nothing to act on, reply politely and do
        nothing; otherwise resolve the most recent PENDING_APPROVAL trade by
        reusing the same `_handle_approval` path as the JSON contract, and note
        if other pending trades still need a decision.
        """
        verb = "approve" if decision == "APPROVE" else "reject"
        if not self.pending_trades:
            await tools.send_message(
                content=(
                    f"@{self.fund_manager_handle} There are no trades awaiting "
                    f"approval right now, so there is nothing to {verb}."
                ),
                mentions=[self.fund_manager_handle],
            )
            return

        # Most recently proposed trade is the one a bare "approve" refers to.
        trade_id = list(self.pending_trades)[-1]
        synthetic = {
            "kind": "approval_response",
            "payload": {"status": decision, "trade_id": trade_id},
        }
        await self._finalize(self._handle_approval(synthetic), tools, msg)

        # If the manager had several trades queued, a single word only resolved
        # one — tell them how many remain so nothing is silently left hanging.
        remaining = len(self.pending_trades)
        if remaining:
            await tools.send_message(
                content=(
                    f"@{self.fund_manager_handle} Note: {remaining} other "
                    f"trade(s) still await your decision. Reply per trade, or "
                    "send a JSON approval_response with the specific trade_id."
                ),
                mentions=[self.fund_manager_handle],
            )

    async def _finalize(self, execution_log: dict, tools: Any, msg: PlatformMessage) -> None:
        """Commit any new book, broadcast the log, and persist snapshot + ledger."""
        # Only a committed trade carries a new book; refusals/PENDING leave it as-is.
        if isinstance(execution_log.get("portfolio_after"), dict):
            self.portfolio = dict(execution_log["portfolio_after"])
            tx = execution_log.get("transaction") or {}
            if "session_exposure_pct" in tx:
                self.session_exposure_pct = int(tx["session_exposure_pct"])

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

        # Persist the latest snapshot for the frontend, AND append a tamper-evident,
        # hash-chained record to the audit ledger (history is never overwritten).
        _save_axiom_state(log_envelope)
        try:
            append_ledger(log_envelope)
        except OSError as exc:
            print(f"[{AGENT_NAME}] WARNING: could not append to audit ledger: {exc}")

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

        # Human-in-the-loop: a fund_manager reply approving/vetoing a pending
        # trade re-enters here (it @mentions us). Authenticity is the sender
        # handle — the platform's identity boundary, adequate for this demo.
        if (
            envelope
            and envelope.get("kind") == "approval_response"
            and self._is_fund_manager(msg.sender_name)
        ):
            await self._finalize(self._handle_approval(envelope), tools, msg)
            return

        # Natural-language sign-off from the human (Band web UI). A fund manager
        # shouldn't have to type JSON — accept a plain "approve" / "reject" and
        # resolve it against the most recent PENDING_APPROVAL trade. Gated on the
        # sender being the fund manager, so agent-to-agent traffic still requires
        # the strict JSON contract (only risk_payload reaches the executor below).
        if self._is_fund_manager(msg.sender_name) and (
            not envelope or envelope.get("kind") != "risk_payload"
        ):
            decision = _parse_text_decision(msg.content)
            if decision is not None:
                await self._handle_text_decision(decision, tools, msg)
                return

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
                        # Non-committing preview, then the human-approval gate:
                        # material trades are held; small ones pass straight through.
                        proposed = execute_rebalance(
                            risk_payload, self.portfolio, verified=True,
                            session_remaining=self._session_remaining(),
                            session_exposure_pct=self.session_exposure_pct,
                        )
                        execution_log = self._gate(proposed, risk_payload)
                    except (KeyError, ValueError, TypeError) as exc:
                        execution_log = _refusal_log(
                            "NO_ACTION",
                            f"Executor aborted on malformed payload: "
                            f"{type(exc).__name__}: {exc}",
                            risk_payload, self.portfolio, verified=True,
                        )

        await self._finalize(execution_log, tools, msg)


if __name__ == "__main__":
    from oracle_agent import fetch_macro_event
    from analyst_agent import evaluate

    risk = evaluate(fetch_macro_event(mock=True))
    ok, reason = verify_chain(risk)
    print(f"chain verification: {ok} — {reason}")
    log = execute_rebalance(risk, verified=ok) if ok else {"status": "CHAIN_REJECTED", "reason": reason}
    print(json.dumps(log, indent=2))
