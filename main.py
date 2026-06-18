"""Accountable Macro-Fund — Phase 4: Band-integrated workflow.

Agents no longer call each other; every handoff is a Band room message
routed by @mention:

    fund_manager --@oracle_agent--> Oracle
    Oracle    --trust_payload  @analyst_agent-->   Analyst
    Analyst   --risk_payload   @portfolio_agent--> Portfolio   (or HALT -> @fund_manager)
    Portfolio --execution_log  @fund_manager-->    human

Modes:
    python main.py                 Local Band room (offline emulation, no creds).
    python main.py --live oracle   Connect ONE agent to Band Cloud and serve.
    python main.py --live analyst  (one process per agent_id, per SDK guidance;
    python main.py --live portfolio the human kicks off from the Band room UI)

Demo knobs:
    MOCK_TRUST_SCORE=55 python main.py   -> Analyst trust gate HALTS the chain.
    MOCK_VOLATILITY_SCORE=9 python main.py -> panic tier; trade throttled hard.
    MOCK_APPROVAL=REJECT python main.py  -> fund manager vetoes the held trade.

Live mode requires per-agent Band credentials in .env (see .env.example).
"""

import argparse
import asyncio
import json
import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from oracle_agent import OracleAdapter
from analyst_agent import AnalystAdapter
from portfolio_agent import PortfolioAdapter

ORACLE_HANDLE = os.getenv("ORACLE_HANDLE", "oracle_agent")
ANALYST_HANDLE = os.getenv("ANALYST_HANDLE", "analyst_agent")
PORTFOLIO_HANDLE = os.getenv("PORTFOLIO_HANDLE", "portfolio_agent")
FUND_MANAGER_HANDLE = os.getenv("FUND_MANAGER_HANDLE", "fund_manager")

USE_MOCK_ORACLE = os.getenv("USE_MOCK_ORACLE", "true").lower() != "false"


def _build_adapter(role: str):
    if role == "oracle":
        return OracleAdapter(mock=USE_MOCK_ORACLE)
    if role == "analyst":
        return AnalystAdapter()
    if role == "portfolio":
        return PortfolioAdapter()
    raise ValueError(f"unknown role: {role}")


async def run_local() -> None:
    """Run the full 3-agent workflow through the local Band room emulation."""
    from band_local import LocalBandRoom

    room = LocalBandRoom("macro-fund-war-room")
    # Hold the Portfolio adapter so we can drive the human approval loop below.
    portfolio_adapter = _build_adapter("portfolio")
    room.add_agent(ORACLE_HANDLE, _build_adapter("oracle"))
    room.add_agent(ANALYST_HANDLE, _build_adapter("analyst"))
    room.add_agent(PORTFOLIO_HANDLE, portfolio_adapter)

    # The human fund manager opens the workflow by mentioning the Oracle —
    # exactly what they would type in the Band room UI in live mode.
    await room.post(
        sender_name=FUND_MANAGER_HANDLE,
        content=(
            "Scan for breaking macroeconomic events and start the governed "
            "rebalancing workflow."
        ),
        mentions=[ORACLE_HANDLE],
        sender_type="user",
    )
    await room.run_until_idle()

    # Human-in-the-loop: a material trade is held as PENDING_APPROVAL until the
    # fund manager signs off. In the live Band room the human types this reply
    # in the UI; locally we simulate their decision (MOCK_APPROVAL=APPROVE|REJECT)
    # and drain the room again so the Portfolio can act on it.
    decision = os.getenv("MOCK_APPROVAL", "APPROVE").upper()
    pending = list(portfolio_adapter.pending_trades)
    if pending:
        print(f"\n--- {len(pending)} trade(s) awaiting fund_manager sign-off "
              f"(MOCK_APPROVAL={decision}) ---")
        for trade_id in pending:
            await room.post(
                sender_name=FUND_MANAGER_HANDLE,
                content=json.dumps({
                    "kind": "approval_response",
                    "payload": {"status": decision, "trade_id": trade_id},
                }),
                mentions=[PORTFOLIO_HANDLE],
                sender_type="user",
            )
        await room.run_until_idle()

    final = room.transcript[-1]
    try:
        kind = json.loads(final.content).get("kind")
    except (json.JSONDecodeError, TypeError):
        kind = "text"
    print(f"\n=== Workflow complete: {len(room.transcript)} room messages, "
          f"final message kind: {kind} ===")


async def run_live(role: str) -> None:
    """Connect one agent to Band Cloud and serve until interrupted.

    Each agent runs in its own process (one process per agent_id). Required
    env vars per role, e.g. for oracle: ORACLE_AGENT_ID, ORACLE_API_KEY.
    """
    from band import Agent

    prefix = role.upper()
    agent_id = os.environ.get(f"{prefix}_AGENT_ID")
    api_key = os.environ.get(f"{prefix}_API_KEY")
    if not agent_id or not api_key:
        raise SystemExit(
            f"Missing {prefix}_AGENT_ID / {prefix}_API_KEY in environment. "
            "Get Band credentials from the hackathon onboarding and fill .env."
        )

    kwargs = {}
    if os.environ.get("BAND_REST_URL"):
        kwargs["rest_url"] = os.environ["BAND_REST_URL"]
    if os.environ.get("BAND_WS_URL"):
        kwargs["ws_url"] = os.environ["BAND_WS_URL"]

    agent = Agent.create(
        adapter=_build_adapter(role),
        agent_id=agent_id,
        api_key=api_key,
        **kwargs,
    )
    print(f"[{role}] connecting to Band as agent_id={agent_id[:8]}… "
          "(Ctrl+C to stop)")
    await agent.run()


def main() -> None:
    parser = argparse.ArgumentParser(description="Accountable Macro-Fund on Band")
    parser.add_argument(
        "--live",
        choices=["oracle", "analyst", "portfolio"],
        help="Connect this one agent to Band Cloud (default: run local room demo)",
    )
    args = parser.parse_args()

    if args.live:
        asyncio.run(run_live(args.live))
    else:
        asyncio.run(run_local())


if __name__ == "__main__":
    main()
