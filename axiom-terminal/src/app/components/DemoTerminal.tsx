"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChevronRight,
  Loader2,
  Radio,
  ShieldCheck,
  Terminal,
  X,
  Zap,
} from "lucide-react";
import type { AxiomState } from "@/lib/axiom";
import {
  DEMO_EXECUTED_STATE,
  DEMO_EXECUTED_STEP,
  DEMO_STEPS,
  type DemoStep,
} from "@/lib/demo";
import DashboardView from "./DashboardView";

/**
 * Interactive UI Demo Mode (NEXT_PUBLIC_DEMO_MODE=true).
 *
 * Renders the dashboard from client-owned state and overlays a scripted
 * re-enactment of the Oracle → Analyst → Portfolio workflow. The transcript
 * reveals one step at a time; the human-in-the-loop APPROVE action then swaps
 * the live dashboard to the EXECUTED state (Tech 14% / Cash 22%). No backend,
 * no model calls — purely a frontend demo, as the disclaimer states.
 */
export default function DemoTerminal({ baseState }: { baseState: AxiomState }) {
  // The dashboard renders from THIS state — approving the demo trade swaps it.
  const [state, setState] = useState<AxiomState>(baseState);
  const [open, setOpen] = useState(false);
  const [visible, setVisible] = useState(0); // revealed pre-approval steps
  const [approved, setApproved] = useState(false);
  const logRef = useRef<HTMLDivElement>(null);

  const allRevealed = visible >= DEMO_STEPS.length;
  // A reply is "in flight" whenever the next scripted step hasn't landed yet.
  const typing = open && !approved && !allRevealed;

  // Reveal the scripted steps one at a time (1–2s apart) while the modal is open.
  useEffect(() => {
    if (!open || approved || allRevealed) return;
    const delay = visible === 0 ? 500 : 1100 + visible * 300; // ~1–2s
    const t = setTimeout(() => setVisible((v) => v + 1), delay);
    return () => clearTimeout(t);
  }, [open, visible, approved, allRevealed]);

  // Keep the transcript pinned to the latest line.
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" });
  }, [visible, approved]);

  function run() {
    setState(baseState); // reset the dashboard if re-running
    setApproved(false);
    setVisible(0);
    setOpen(true);
  }

  function approve() {
    setApproved(true);
    setState(DEMO_EXECUTED_STATE); // <-- updates the main dashboard
  }

  return (
    <>
      <DashboardView state={state} liveRefresh={false} />

      {/* ── Floating trigger + honest disclaimer ─────────────────── */}
      {!open && (
        <div className="fixed bottom-5 right-5 z-40 flex flex-col items-end gap-1.5">
          <button
            onClick={run}
            className="group relative flex items-center gap-2.5 overflow-hidden rounded-lg border border-emerald-400/40 bg-gradient-to-r from-emerald-500/20 via-emerald-400/15 to-cyan-500/20 px-5 py-3 font-mono text-sm font-semibold uppercase tracking-wider text-emerald-200 shadow-[0_0_30px_-6px_rgba(52,211,153,0.7)] transition-all hover:border-emerald-300/70 hover:text-white hover:shadow-[0_0_40px_-4px_rgba(52,211,153,0.95)]"
          >
            <span className="absolute inset-0 -translate-x-full bg-gradient-to-r from-transparent via-white/15 to-transparent transition-transform duration-700 group-hover:translate-x-full" />
            <Zap size={16} className="text-emerald-300" />
            Run Autonomous Demo Workflow
          </button>
          <p className="max-w-[18rem] text-right font-mono text-[10px] leading-tight text-zinc-500">
            Interactive UI Demo — See Video &amp; GitHub for Live Backend
          </p>
        </div>
      )}

      {/* ── Terminal-styled modal / side panel ───────────────────── */}
      {open && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm"
          onClick={() => setOpen(false)}
        >
          <div
            className="flex h-full w-full max-w-md flex-col border-l border-emerald-400/20 bg-[#070a09] shadow-[0_0_60px_-10px_rgba(0,0,0,0.9)] sm:max-w-lg"
            onClick={(e) => e.stopPropagation()}
          >
            {/* title bar */}
            <div className="flex items-center justify-between border-b border-white/[0.07] bg-white/[0.02] px-4 py-3">
              <div className="flex items-center gap-2.5">
                <Terminal size={15} className="text-emerald-400" />
                <span className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-zinc-300">
                  Band // Live Workflow Simulation
                </span>
              </div>
              <div className="flex items-center gap-3">
                <span className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-emerald-400/80">
                  <Radio size={11} className="animate-pulse" />
                  {approved ? "executed" : allRevealed ? "awaiting sign-off" : "streaming"}
                </span>
                <button
                  onClick={() => setOpen(false)}
                  className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-white/5 hover:text-zinc-200"
                  aria-label="Close demo"
                >
                  <X size={16} />
                </button>
              </div>
            </div>

            {/* chat log */}
            <div ref={logRef} className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
              {DEMO_STEPS.slice(0, visible).map((step) => (
                <ChatBubble key={step.id} step={step} />
              ))}
              {approved && <ChatBubble step={DEMO_EXECUTED_STEP} />}

              {typing && !approved && (
                <div className="flex items-center gap-2 px-1 font-mono text-[11px] text-zinc-500">
                  <Loader2 size={12} className="animate-spin text-emerald-400/70" />
                  agent is responding…
                </div>
              )}
            </div>

            {/* action dock */}
            <div className="border-t border-white/[0.07] bg-white/[0.02] px-4 py-4">
              {!allRevealed && (
                <p className="text-center font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-600">
                  Oracle → Analyst → Portfolio · streaming…
                </p>
              )}

              {allRevealed && !approved && (
                <button
                  onClick={approve}
                  className="group relative flex w-full items-center justify-center gap-2.5 overflow-hidden rounded-lg border border-amber-300/60 bg-gradient-to-r from-amber-500/25 via-amber-400/20 to-orange-500/25 px-4 py-3.5 font-mono text-sm font-bold uppercase tracking-wider text-amber-100 shadow-[0_0_28px_-4px_rgba(251,191,36,0.8)] transition-all hover:border-amber-200 hover:text-white hover:shadow-[0_0_40px_-2px_rgba(251,191,36,1)]"
                >
                  <span className="absolute inset-0 animate-pulse bg-amber-400/[0.06]" />
                  <span className="relative">✍️ Click to give Compliance Sign-off (Approve)</span>
                </button>
              )}

              {approved && (
                <div className="flex flex-col gap-3">
                  <div className="flex items-center justify-center gap-2 rounded-lg border border-emerald-400/30 bg-emerald-400/[0.08] px-4 py-3 font-mono text-xs font-medium uppercase tracking-wider text-emerald-200">
                    <ShieldCheck size={15} className="text-emerald-400" />
                    Trade executed · dashboard updated
                  </div>
                  <button
                    onClick={() => setOpen(false)}
                    className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-4 py-2.5 font-mono text-xs uppercase tracking-wider text-zinc-300 transition-colors hover:border-emerald-400/40 hover:text-emerald-200"
                  >
                    View updated dashboard
                    <ChevronRight size={14} />
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}

/** One message in the simulated Band chat log. */
function ChatBubble({ step }: { step: DemoStep }) {
  return (
    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
      <div className="mb-2 flex items-center gap-2">
        <span
          className={`rounded border px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider ${step.accent}`}
        >
          {step.role}
        </span>
        <span className="font-mono text-[11px] text-zinc-400">{step.sender}</span>
      </div>
      {step.kind === "json" ? (
        <pre className="overflow-x-auto rounded-md border border-white/[0.06] bg-black/50 p-3 font-mono text-[10.5px] leading-relaxed text-cyan-200/90">
          {step.body}
        </pre>
      ) : step.kind === "status" ? (
        <p className="whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-zinc-300">
          {step.body}
        </p>
      ) : (
        <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-zinc-200">
          {step.body}
        </p>
      )}
    </div>
  );
}
