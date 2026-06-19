import type { AxiomState } from "./axiom";

/**
 * Interactive UI Demo Mode data (frontend-only).
 *
 * This is a *scripted* re-enactment of the Oracle → Analyst → Portfolio
 * workflow for environments where the Python backend isn't running (e.g. the
 * static Vercel deploy). Nothing here calls a model or signs a real payload —
 * it replays a representative run so a visitor can feel the human-in-the-loop
 * approval gate. The honest disclaimer in the UI says exactly this.
 */

/** The 1994 Greenspan precedent justification, reused in the chat + dashboard. */
export const DEMO_JUSTIFICATION =
  "HISTORICAL PRECEDENT — 1994 Greenspan: The cleanest analogue to Chairman Warsh's 'hawkish hold' is the 1994 Greenspan campaign. After a long stretch of accommodation, Greenspan moved pre-emptively against inflation that had not yet shown up in the data, doubling the funds rate from 3% to 6% across the year. The *signal* — not the immediate move — repriced the whole curve: the 2-year ran ahead of the Fed and long-duration, rate-sensitive growth equities de-rated first, well before any earnings damage appeared. Warsh holding rates while declaring 'inflation is a choice' is the same regime signal: a central bank building credibility that it will choose disinflation over growth. The 1994 lesson is to get defensive on the most rate-sensitive book — Tech — on the signal, not the confirmation. SIZING: I requested a 22-point rotation out of Tech into Cash; conviction is high (the 16bp 2-year spike is tape-confirmed price action, not narrative), but I size to an 8/10 volatility regime rather than a maximal shift, leaving room for a data-dependent reversal.";

/** The Oracle's signed trust payload, shown as a JSON block in the chat log. */
export const DEMO_ORACLE_PAYLOAD = {
  payload_id: "ac3c1a53fd02b91d7b24e33cb2b4cd99b38f61224f739460f8a8725875c0dce8",
  kind: "trust_payload",
  event:
    "Fed holds rates; Chairman Warsh signals 'inflation is a choice', drops forward guidance",
  impacted_sector: "Tech",
  market_direction: "Negative",
  trust_score: 84,
  market_volatility_score: 8,
  cross_references: 4,
  sources: ["Reuters", "CNBC", "Bloomberg", "WSJ"],
  summary:
    "FOMC left the target range unchanged, but Chairman Kevin Warsh's hawkish tone and the removal of forward guidance drove a >16bp spike in the 2-year yield; markets pulled hike expectations forward to October.",
};

export type DemoStep = {
  id: string;
  /** Display name of the speaker. */
  sender: string;
  /** Short role tag rendered beside the name. */
  role: "HUMAN" | "ORACLE" | "ANALYST" | "PORTFOLIO";
  /** Tailwind accent for the speaker tag. */
  accent: string;
  kind: "text" | "json" | "status";
  body: string;
};

/**
 * The pre-approval transcript. Revealed one entry at a time (1–2s apart) once
 * the modal opens. The approve action then appends the EXECUTED step.
 */
export const DEMO_STEPS: DemoStep[] = [
  {
    id: "user-prompt",
    sender: "Bora Sezer",
    role: "HUMAN",
    accent: "text-sky-300 border-sky-400/30 bg-sky-400/10",
    kind: "text",
    body: "@oracle-agent Scan for breaking macroeconomic events and open a governed rebalancing workflow if you find a material one.",
  },
  {
    id: "oracle-response",
    sender: "oracle_agent",
    role: "ORACLE",
    accent: "text-cyan-300 border-cyan-400/30 bg-cyan-400/10",
    kind: "json",
    body: JSON.stringify(DEMO_ORACLE_PAYLOAD, null, 2),
  },
  {
    id: "analyst-response",
    sender: "analyst_agent",
    role: "ANALYST",
    accent: "text-violet-300 border-violet-400/30 bg-violet-400/10",
    kind: "text",
    body:
      "STATUS: APPROVED · impacted_sector=Tech · market_direction=Negative · requested_pct=22\n\n" +
      DEMO_JUSTIFICATION,
  },
  {
    id: "portfolio-pending",
    sender: "portfolio_agent",
    role: "PORTFOLIO",
    accent: "text-amber-300 border-amber-400/30 bg-amber-400/10",
    kind: "status",
    body:
      "PENDING_APPROVAL — Reallocation ≥ materiality threshold. Volatility 8/10 throttled the order from 22% to a 15% dynamic cap. The book has NOT moved. Awaiting fund-manager sign-off.",
  },
];

/** Appended to the transcript after the human clicks APPROVE. */
export const DEMO_EXECUTED_STEP: DemoStep = {
  id: "portfolio-executed",
  sender: "portfolio_agent",
  role: "PORTFOLIO",
  accent: "text-emerald-300 border-emerald-400/30 bg-emerald-400/10",
  kind: "status",
  body:
    "EXECUTED — Sign-off received from Bora Sezer. Applied 15% Tech → Cash. Chain re-verified (Oracle → Analyst → Portfolio · SHA-256) and written to the tamper-evident ledger.",
};

/**
 * Dashboard state BEFORE the demo runs: a calm, previously-executed cycle so
 * the terminal looks alive. Its `portfolio_after` is the `portfolio_before` of
 * the demo trade — continuity across the two cycles.
 */
export const DEMO_BASE_STATE: AxiomState = {
  kind: "execution_log",
  from: "portfolio_agent",
  in_reply_to: "demo-prior-cycle",
  payload: {
    payload_id:
      "demo0000000000000000000000000000000000000000000000000000000000base",
    agent: "portfolio_agent",
    timestamp: "2026-06-19T13:55:00+00:00",
    status: "EXECUTED",
    transaction: {
      from_sector: "Energy",
      to_sector: "Bonds",
      requested_pct: 4,
      applied_pct: 4,
      market_volatility_score: 3,
      dynamic_cap_pct: 25,
      floor_pct: 5,
      capped: false,
      volatility_capped: false,
      floor_protected: false,
      exposure_capped: false,
      session_exposure_pct: 4,
      session_cap_pct: 40,
    },
    portfolio_before: { Tech: 29, Energy: 34, Healthcare: 20, Bonds: 10, Cash: 7 },
    portfolio_after: { Tech: 29, Energy: 30, Healthcare: 20, Bonds: 14, Cash: 7 },
    chain_of_trust: {
      oracle_payload_id:
        "demo0000000000000000000000000000000000000000000000000000000oracle0",
      analyst_payload_id:
        "demo0000000000000000000000000000000000000000000000000000000analyst",
      analyst_agent: "analyst_agent",
      analyst_timestamp: "2026-06-19T13:54:30+00:00",
      analyst_justification:
        "Routine calm-market rebalance: a small 4-point Energy → Bonds rotation to trim cyclical beta. Volatility 3/10 (calm) — no throttling required.",
      verified: true,
    },
  },
};

/**
 * Dashboard state AFTER the human approves the demo trade. Tech drops to 14%,
 * Cash rises to 22%, status EXECUTED — a self-consistent 15-point Tech → Cash
 * transfer (29→14, 7→22), throttled from the analyst's requested 22% by the
 * 8/10 volatility cap.
 */
export const DEMO_EXECUTED_STATE: AxiomState = {
  kind: "execution_log",
  from: "portfolio_agent",
  in_reply_to: "demo-warsh-fed-hold",
  payload: {
    payload_id:
      "demo0000000000000000000000000000000000000000000000000portfolioexec",
    agent: "portfolio_agent",
    timestamp: "2026-06-19T14:30:00+00:00",
    status: "EXECUTED",
    transaction: {
      from_sector: "Tech",
      to_sector: "Cash",
      requested_pct: 22,
      applied_pct: 15,
      market_volatility_score: 8,
      dynamic_cap_pct: 15,
      floor_pct: 5,
      capped: true,
      volatility_capped: true,
      floor_protected: false,
      exposure_capped: false,
      session_exposure_pct: 15,
      session_cap_pct: 40,
    },
    portfolio_before: { Tech: 29, Energy: 30, Healthcare: 20, Bonds: 14, Cash: 7 },
    portfolio_after: { Tech: 14, Energy: 30, Healthcare: 20, Bonds: 14, Cash: 22 },
    chain_of_trust: {
      oracle_payload_id: DEMO_ORACLE_PAYLOAD.payload_id,
      analyst_payload_id:
        "38d0944b19fd38bc519cec06696674f3152ce4a3e8c1c8d14a2d72c50a65f4e3",
      analyst_agent: "analyst_agent",
      analyst_timestamp: "2026-06-19T14:29:30+00:00",
      analyst_justification: DEMO_JUSTIFICATION,
      verified: true,
      approval: {
        status: "APPROVED",
        by: "Bora Sezer",
        trade_id:
          "demo000000000000000000000000000000000000000000000000000000trade",
        decided_at: "2026-06-19T14:30:00+00:00",
      },
    },
  },
};
