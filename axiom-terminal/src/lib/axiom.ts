import { readFile } from "node:fs/promises";
import path from "node:path";

/**
 * Shape of ../axiom_state.json, emitted by the autonomous portfolio agent.
 * Mirrors the `execution_log` envelope produced by the backend.
 */
export type Sector = "Tech" | "Energy" | "Healthcare" | "Bonds" | "Cash";

export type PortfolioAllocation = Record<Sector, number>;

export interface AxiomTransaction {
  from_sector: Sector;
  to_sector: Sector;
  requested_pct: number;
  applied_pct: number;
  /** Legacy static cap (Phase 1). Optional — superseded by dynamic_cap_pct. */
  cap_pct?: number;
  capped: boolean;
  // Phase 2 "Dynamic Risk Engine" telemetry.
  market_volatility_score: number;
  dynamic_cap_pct: number;
  floor_pct: number;
  volatility_capped: boolean;
  floor_protected: boolean;
  // Phase 4 cumulative per-session exposure cap.
  exposure_capped?: boolean;
  session_exposure_pct?: number;
  session_cap_pct?: number;
}

export interface ChainOfTrust {
  oracle_payload_id: string;
  /** Analyst's own signature (Phase 2 full-chain signing). */
  analyst_payload_id?: string;
  analyst_agent?: string;
  analyst_timestamp?: string;
  analyst_justification?: string;
  /** Executor independently re-verified the full Oracle→Analyst chain. */
  verified?: boolean;
  /** Present on CHAIN_REJECTED / NO_ACTION envelopes. */
  analyst_status?: string;
  /** Pre-trade human sign-off (Phase 4 approval gate). */
  approval?: {
    status: "PENDING" | "APPROVED" | "REJECTED";
    by?: string;
    trade_id?: string;
    decided_at?: string;
  };
}

export interface AxiomPayload {
  agent: string;
  timestamp: string;
  status: string;
  /** Portfolio's own signature over this execution log (third chain hop). */
  payload_id?: string;
  /** Absent on NO_ACTION / CHAIN_REJECTED envelopes. */
  transaction?: AxiomTransaction;
  portfolio_before?: PortfolioAllocation;
  portfolio_after?: PortfolioAllocation;
  /** Present on rejection envelopes (no trade executed). */
  portfolio?: PortfolioAllocation;
  reason?: string;
  /** Present on PENDING_APPROVAL: the trade that WILL execute if signed off. */
  preview?: AxiomTransaction;
  /** Pending trade identifier (PENDING_APPROVAL envelopes). */
  trade_id?: string;
  chain_of_trust: ChainOfTrust;
}

export interface AxiomState {
  kind: string;
  from: string;
  in_reply_to: string;
  payload: AxiomPayload;
}

/** Ordered list of sectors so visualisations stay stable across renders. */
export const SECTOR_ORDER: Sector[] = [
  "Tech",
  "Energy",
  "Healthcare",
  "Bonds",
  "Cash",
];

/**
 * Per-sector palette tuned for the dark "terminal" aesthetic.
 * `bar` drives the gradient fill, `text`/`ring` accent the labels.
 */
export const SECTOR_THEME: Record<
  Sector,
  { label: Sector; bar: string; text: string; ring: string; dot: string }
> = {
  Tech: {
    label: "Tech",
    bar: "from-cyan-400 to-sky-500",
    text: "text-cyan-300",
    ring: "ring-cyan-400/30",
    dot: "bg-cyan-400",
  },
  Energy: {
    label: "Energy",
    bar: "from-amber-300 to-orange-500",
    text: "text-amber-300",
    ring: "ring-amber-400/30",
    dot: "bg-amber-400",
  },
  Healthcare: {
    label: "Healthcare",
    bar: "from-emerald-300 to-teal-500",
    text: "text-emerald-300",
    ring: "ring-emerald-400/30",
    dot: "bg-emerald-400",
  },
  Bonds: {
    label: "Bonds",
    bar: "from-violet-400 to-fuchsia-500",
    text: "text-violet-300",
    ring: "ring-violet-400/30",
    dot: "bg-violet-400",
  },
  Cash: {
    label: "Cash",
    bar: "from-lime-300 to-green-500",
    text: "text-lime-300",
    ring: "ring-lime-400/30",
    dot: "bg-lime-400",
  },
};

/**
 * Volatility tiers mirror the backend's dynamic-cap thresholds
 * (portfolio_agent.py: HIGH_VOLATILITY=8, LOW_VOLATILITY=3). The frontend uses
 * the same bands so the UI "goes risk-off" exactly when the engine does.
 */
export type VolatilityTier = "calm" | "elevated" | "panic";

export function volatilityTier(score: number): VolatilityTier {
  if (score >= 8) return "panic";
  if (score <= 3) return "calm";
  return "elevated";
}

/** Literal Tailwind class sets per tier (no dynamic class names → JIT-safe). */
export const TIER_THEME: Record<
  VolatilityTier,
  { label: string; text: string; bar: string; border: string; bg: string; glow: string }
> = {
  calm: {
    label: "CALM",
    text: "text-emerald-300",
    bar: "from-emerald-400 to-teal-500",
    border: "border-emerald-400/30",
    bg: "bg-emerald-400/[0.06]",
    glow: "shadow-[0_0_20px_-6px_rgba(52,211,153,0.7)]",
  },
  elevated: {
    label: "ELEVATED",
    text: "text-amber-300",
    bar: "from-amber-300 to-orange-500",
    border: "border-amber-400/30",
    bg: "bg-amber-400/[0.06]",
    glow: "shadow-[0_0_20px_-6px_rgba(251,191,36,0.7)]",
  },
  panic: {
    label: "PANIC",
    text: "text-rose-300",
    bar: "from-rose-400 to-red-600",
    border: "border-rose-400/30",
    bg: "bg-rose-400/[0.06]",
    glow: "shadow-[0_0_22px_-5px_rgba(244,63,94,0.8)]",
  },
};

/**
 * Resolve the state file. The backend writes it one level above the app
 * (`../axiom_state.json`); allow an override via AXIOM_STATE_PATH for deploys.
 */
function resolveStatePath(): string {
  return (
    process.env.AXIOM_STATE_PATH ??
    path.join(process.cwd(), "..", "axiom_state.json")
  );
}

/**
 * Read and parse the latest execution log. Returns `null` when the file is
 * absent or malformed so the UI can render a graceful "awaiting signal" state
 * instead of crashing the route.
 */
export async function readAxiomState(): Promise<AxiomState | null> {
  try {
    const raw = await readFile(resolveStatePath(), "utf-8");
    return JSON.parse(raw) as AxiomState;
  } catch {
    return null;
  }
}
