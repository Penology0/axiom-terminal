import { readFile } from "node:fs/promises";
import path from "node:path";
import type { AxiomState } from "./axiom";

/**
 * Server-only data layer for the Axiom Terminal. Kept separate from
 * `axiom.ts` (types + pure theme constants) so client components can import
 * the shared types/constants without pulling `node:fs` into the browser bundle.
 *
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
