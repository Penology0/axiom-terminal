"""Shared cryptographic signing & audit primitives for the Axiom multi-agent chain.

This module centralizes the cryptographic plumbing that makes the
Oracle -> Analyst -> Portfolio pipeline auditable end-to-end:

    * `sign_payload` / `verify_payload` — per-hop SHA-256 notarization. Each
      agent signs the payload it emits; any downstream agent (or an external
      auditor) recomputes the hash from the payload content and confirms it was
      not altered in transit. Because the Analyst nests the *full signed Oracle
      payload* inside its own signed payload, the Portfolio can verify the
      ENTIRE chain, not just the link directly above it.

    * `append_ledger` / `read_ledger` / `verify_ledger` — an append-only,
      hash-chained audit ledger (`axiom_ledger.jsonl`). Each line carries the
      hash of the previous entry, so any retroactive edit to history breaks the
      chain and is detectable. This is the tamper-evident record a "regulated"
      workflow needs; `axiom_state.json` remains the latest-snapshot view.

Hash inputs use canonical JSON (`sort_keys=True`, compact separators) so the
digest is stable across processes and serialization round-trips through Band.
"""

import hashlib
import json
import os

# The ledger lives next to this module (project root) regardless of CWD.
LEDGER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axiom_ledger.jsonl")
# Genesis hash for the first ledger entry (no predecessor).
GENESIS_HASH = "0" * 64


# --------------------------------------------------------------------------
# Per-hop payload signing
# --------------------------------------------------------------------------

def _canonical(payload: dict) -> str:
    """Deterministic JSON encoding used for every hash in the system."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sign_payload(payload: dict) -> dict:
    """Return a copy of `payload` with a SHA-256 `payload_id` prepended.

    The id is the digest of the payload's canonical JSON. Nested already-signed
    payloads keep their own `payload_id` inside the signed content, so signing
    a parent also notarizes every child it embeds.
    """
    payload_id = _digest(_canonical(payload))
    return {"payload_id": payload_id, **payload}


def verify_payload(signed_payload: dict) -> bool:
    """Recompute the hash of a signed payload and check it matches payload_id."""
    if not isinstance(signed_payload, dict) or "payload_id" not in signed_payload:
        return False
    payload = {k: v for k, v in signed_payload.items() if k != "payload_id"}
    return signed_payload.get("payload_id") == _digest(_canonical(payload))


# --------------------------------------------------------------------------
# Append-only, hash-chained audit ledger
# --------------------------------------------------------------------------

def _entry_hash(seq: int, prev_entry_hash: str, entry: dict) -> str:
    """Tamper-evident link: digest over (seq, prev hash, canonical entry)."""
    return _digest(f"{seq}|{prev_entry_hash}|{_canonical(entry)}")


def read_ledger(path: str | None = None) -> list[dict]:
    """Return all ledger records in order. Missing/empty file -> []."""
    path = path or LEDGER_FILE
    records: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    except FileNotFoundError:
        return []
    return records


def append_ledger(entry: dict, path: str | None = None) -> dict:
    """Append one hash-chained record wrapping `entry` and return the record.

    The record is `{seq, prev_entry_hash, entry, entry_hash}`. The chain links
    each record to its predecessor; the first record links to GENESIS_HASH.
    Append-only (`"a"` mode) — history is never rewritten.
    """
    path = path or LEDGER_FILE
    existing = read_ledger(path)
    seq = len(existing)
    prev_entry_hash = existing[-1]["entry_hash"] if existing else GENESIS_HASH
    record = {
        "seq": seq,
        "prev_entry_hash": prev_entry_hash,
        "entry": entry,
        "entry_hash": _entry_hash(seq, prev_entry_hash, entry),
    }
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return record


def verify_ledger(path: str | None = None) -> tuple[bool, str]:
    """Walk the chain and confirm every link is intact.

    Returns (ok, reason). Detects: recomputed-hash mismatch (an entry was
    edited) and broken prev-hash links (an entry was inserted/removed/reordered).
    """
    records = read_ledger(path)
    prev = GENESIS_HASH
    for i, rec in enumerate(records):
        if rec.get("seq") != i:
            return False, f"seq mismatch at index {i}: {rec.get('seq')}"
        if rec.get("prev_entry_hash") != prev:
            return False, f"broken chain at seq {i}: prev hash does not match"
        expected = _entry_hash(i, prev, rec.get("entry", {}))
        if rec.get("entry_hash") != expected:
            return False, f"tampered entry at seq {i}: hash mismatch"
        prev = rec["entry_hash"]
    return True, f"ledger intact: {len(records)} record(s)"
