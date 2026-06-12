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
  cap_pct: number;
  capped: boolean;
}

export interface ChainOfTrust {
  oracle_payload_id: string;
  analyst_agent: string;
  analyst_timestamp: string;
  analyst_justification: string;
}

export interface AxiomPayload {
  agent: string;
  timestamp: string;
  status: string;
  transaction: AxiomTransaction;
  portfolio_before: PortfolioAllocation;
  portfolio_after: PortfolioAllocation;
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
