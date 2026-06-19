import { TriangleAlert } from "lucide-react";
import { readAxiomState } from "@/lib/axiom.server";
import { DEMO_BASE_STATE } from "@/lib/demo";
import DashboardView from "./components/DashboardView";
import DemoTerminal from "./components/DemoTerminal";

// Always re-read axiom_state.json at request time — this is a live terminal.
export const dynamic = "force-dynamic";

// Interactive UI Demo Mode (frontend-only). When enabled, the dashboard is
// driven by client state and a scripted workflow overlay instead of the live
// backend file — for deploys (e.g. Vercel) where the Python agents aren't running.
const DEMO_MODE = process.env.NEXT_PUBLIC_DEMO_MODE === "true";

export default async function AxiomTerminal() {
  // Demo mode short-circuits the filesystem read: the simulation owns its state.
  if (DEMO_MODE) {
    return <DemoTerminal baseState={DEMO_BASE_STATE} />;
  }

  const state = await readAxiomState();

  if (!state) {
    return (
      <main className="flex flex-1 items-center justify-center px-6">
        <section className="relative max-w-md rounded-xl border border-white/[0.06] bg-white/[0.015] p-6 text-center shadow-[0_0_0_1px_rgba(0,0,0,0.4),0_20px_60px_-30px_rgba(0,0,0,0.9)] backdrop-blur-sm">
          <span className="pointer-events-none absolute -left-px -top-px h-3 w-3 rounded-tl-xl border-l border-t border-emerald-400/40" />
          <span className="pointer-events-none absolute -right-px -top-px h-3 w-3 rounded-tr-xl border-r border-t border-emerald-400/40" />
          <span className="pointer-events-none absolute -bottom-px -left-px h-3 w-3 rounded-bl-xl border-b border-l border-emerald-400/40" />
          <span className="pointer-events-none absolute -bottom-px -right-px h-3 w-3 rounded-br-xl border-b border-r border-emerald-400/40" />
          <TriangleAlert className="mx-auto mb-4 text-amber-400" size={28} />
          <h1 className="font-mono text-sm uppercase tracking-widest text-zinc-300">
            Awaiting Signal
          </h1>
          <p className="mt-2 text-sm text-zinc-500">
            No <code className="text-zinc-400">axiom_state.json</code> execution
            log could be read. The autonomous agent has not emitted a state yet.
          </p>
        </section>
      </main>
    );
  }

  return <DashboardView state={state} />;
}
