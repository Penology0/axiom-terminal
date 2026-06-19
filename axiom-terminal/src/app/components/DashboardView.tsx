import {
  Activity,
  ArrowRight,
  Banknote,
  Cpu,
  Fingerprint,
  Gauge,
  HeartPulse,
  Landmark,
  Quote,
  ShieldCheck,
  TriangleAlert,
  UserCheck,
  UserX,
  Zap,
  type LucideIcon,
} from "lucide-react";
import {
  SECTOR_ORDER,
  SECTOR_THEME,
  type AxiomState,
  type Sector,
} from "@/lib/axiom";
import LiveRefresh from "./LiveRefresh";
import RiskThrottle from "./RiskThrottle";

/**
 * Presentational dashboard. Pure function of an AxiomState — no data fetching,
 * no Node APIs — so it renders identically whether mounted by the server page
 * (live `axiom_state.json`) or by the client DemoTerminal (scripted state).
 *
 * `liveRefresh` toggles the 15s auto-resync control: on in the real terminal,
 * off in demo mode (where the state is owned by client React state, not a file).
 */

const SECTOR_ICON: Record<Sector, LucideIcon> = {
  Tech: Cpu,
  Energy: Zap,
  Healthcare: HeartPulse,
  Bonds: Landmark,
  Cash: Banknote,
};

function formatTimestamp(iso: string): string {
  try {
    const d = new Date(iso);
    return (
      d.toLocaleString("en-US", {
        timeZone: "UTC",
        year: "numeric",
        month: "short",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      }) + " UTC"
    );
  } catch {
    return iso;
  }
}

/** Decorative bracketed panel — the recurring "terminal module" container. */
function Panel({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`relative rounded-xl border border-white/[0.06] bg-white/[0.015] p-5 shadow-[0_0_0_1px_rgba(0,0,0,0.4),0_20px_60px_-30px_rgba(0,0,0,0.9)] backdrop-blur-sm sm:p-6 ${className}`}
    >
      <span className="pointer-events-none absolute -left-px -top-px h-3 w-3 rounded-tl-xl border-l border-t border-emerald-400/40" />
      <span className="pointer-events-none absolute -right-px -top-px h-3 w-3 rounded-tr-xl border-r border-t border-emerald-400/40" />
      <span className="pointer-events-none absolute -bottom-px -left-px h-3 w-3 rounded-bl-xl border-b border-l border-emerald-400/40" />
      <span className="pointer-events-none absolute -bottom-px -right-px h-3 w-3 rounded-br-xl border-b border-r border-emerald-400/40" />
      {children}
    </section>
  );
}

function SectionLabel({
  icon: Icon,
  children,
}: {
  icon: LucideIcon;
  children: React.ReactNode;
}) {
  return (
    <div className="mb-5 flex items-center gap-2.5">
      <Icon size={15} className="text-emerald-400/80" />
      <h2 className="font-mono text-[11px] font-medium uppercase tracking-[0.25em] text-zinc-400">
        {children}
      </h2>
    </div>
  );
}

/** A static stand-in for <LiveRefresh /> used in demo mode (no file to poll). */
function SnapshotChip() {
  return (
    <span className="flex items-center gap-2 rounded-md border border-zinc-500/20 bg-zinc-500/5 px-3 py-1.5 font-mono text-xs text-zinc-400">
      <span className="h-1.5 w-1.5 rounded-full bg-zinc-500" />
      demo snapshot
    </span>
  );
}

export default function DashboardView({
  state,
  liveRefresh = true,
}: {
  state: AxiomState;
  liveRefresh?: boolean;
}) {
  const { payload } = state;
  const { transaction: tx, portfolio_after, portfolio_before } = payload;
  const trust = payload.chain_of_trust;

  // Pre-trade human approval gate (Phase 4): a material reallocation is HELD as
  // PENDING_APPROVAL — the book has NOT moved — until the fund manager signs
  // off. Surface exactly what will execute, gated behind a human.
  if (payload.status === "PENDING_APPROVAL" && payload.preview) {
    return (
      <main className="mx-auto w-full max-w-3xl flex-1 px-5 pb-20 sm:px-8">
        <header className="flex items-center justify-between border-b border-white/[0.06] py-7">
          <div>
            <h1 className="bg-gradient-to-r from-white via-zinc-200 to-zinc-400 bg-clip-text text-xl font-semibold tracking-tight text-transparent">
              Axiom Terminal
            </h1>
            <p className="font-mono text-[11px] uppercase tracking-[0.3em] text-amber-400/80">
              Awaiting Human Sign-off
            </p>
          </div>
          <div className="flex items-center gap-2 rounded-md border border-amber-400/25 bg-amber-400/[0.08] px-3 py-1.5">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-400" />
            <span className="font-mono text-xs font-medium uppercase tracking-wider text-amber-300">
              Pending Approval
            </span>
          </div>
        </header>

        <Panel className="mt-6 border-amber-400/20">
          <div className="flex items-start gap-3">
            <UserCheck className="mt-0.5 shrink-0 text-amber-400" size={22} />
            <div>
              <h2 className="font-mono text-sm uppercase tracking-widest text-amber-200">
                Material trade held for fund-manager sign-off
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-zinc-400">
                {payload.reason ??
                  "This reallocation exceeds the materiality threshold and will not execute until a human approves it."}
              </p>
              {payload.trade_id && (
                <code className="mt-3 inline-block truncate rounded-md border border-white/[0.06] bg-black/40 px-2.5 py-1.5 font-mono text-[10px] text-amber-200/80">
                  trade_id {payload.trade_id}
                </code>
              )}
            </div>
          </div>
        </Panel>

        {/* The throttle preview: exactly what WILL execute once approved. */}
        <div className="mt-6">
          <RiskThrottle tx={payload.preview} />
        </div>

        <footer className="mt-8 text-center font-mono text-[10px] uppercase tracking-[0.3em] text-zinc-700">
          The book has not moved · awaiting{" "}
          {trust?.approval?.trade_id ? "sign-off" : "human approval"}
        </footer>
      </main>
    );
  }

  // Other non-trade envelopes (CHAIN_REJECTED / NO_ACTION / REJECTED_BY_HUMAN)
  // carry no transaction or before/after book — the executor did not trade.
  // Render the outcome rather than crashing on missing fields.
  if (!tx || !portfolio_after || !portfolio_before) {
    const vetoed = payload.status === "REJECTED_BY_HUMAN";
    const title = vetoed
      ? "Vetoed by Fund Manager — No Trade"
      : payload.status === "CHAIN_REJECTED"
        ? "Chain Verification Failed — No Trade"
        : "No Action — No Trade";
    return (
      <main className="flex flex-1 items-center justify-center px-6">
        <Panel className="max-w-lg text-center">
          {vetoed ? (
            <UserX className="mx-auto mb-4 text-rose-400" size={28} />
          ) : (
            <TriangleAlert className="mx-auto mb-4 text-amber-400" size={28} />
          )}
          <h1 className="font-mono text-sm uppercase tracking-widest text-zinc-300">
            {title}
          </h1>
          <p className="mt-3 text-sm leading-relaxed text-zinc-400">
            {payload.reason ?? "The executor refused to act on this signal."}
          </p>
          <div className="mt-5 flex items-center justify-center gap-2 font-mono text-[10px] uppercase tracking-[0.2em] text-amber-300/80">
            <ShieldCheck size={13} />
            {vetoed
              ? `Vetoed by ${trust?.approval?.by ?? "fund manager"}`
              : `Chain integrity: ${String(trust?.verified ?? false)}`}
          </div>
        </Panel>
      </main>
    );
  }

  const verified = trust.verified ?? false;

  return (
    <main className="relative mx-auto w-full max-w-6xl flex-1 px-5 pb-20 sm:px-8">
      {/* ── Header ─────────────────────────────────────────────── */}
      <header className="flex flex-col gap-5 border-b border-white/[0.06] py-7 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-4">
          <div className="relative grid h-11 w-11 place-items-center rounded-lg border border-emerald-400/30 bg-emerald-400/5">
            <Activity size={20} className="text-emerald-400" />
            <span className="absolute -right-0.5 -top-0.5 h-2 w-2 animate-pulse rounded-full bg-emerald-400 shadow-[0_0_8px_2px_rgba(52,211,153,0.7)]" />
          </div>
          <div>
            <h1 className="bg-gradient-to-r from-white via-zinc-200 to-zinc-400 bg-clip-text text-xl font-semibold tracking-tight text-transparent sm:text-2xl">
              Axiom Terminal
            </h1>
            <p className="font-mono text-[11px] uppercase tracking-[0.3em] text-emerald-400/70">
              Autonomous Macro Fund
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 rounded-md border border-emerald-400/20 bg-emerald-400/[0.07] px-3 py-1.5">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
            <span className="font-mono text-xs font-medium uppercase tracking-wider text-emerald-300">
              {payload.status}
            </span>
          </div>
          {liveRefresh ? <LiveRefresh /> : <SnapshotChip />}
        </div>
      </header>

      {/* ── Meta strip ─────────────────────────────────────────── */}
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-white/[0.06] bg-white/[0.04] sm:grid-cols-4">
        {[
          { k: "Agent", v: payload.agent },
          { k: "Reply To", v: state.in_reply_to },
          { k: "Log Kind", v: state.kind },
          { k: "Executed", v: formatTimestamp(payload.timestamp) },
        ].map((item) => (
          <div key={item.k} className="bg-[#0a0c0b] px-4 py-3">
            <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-500">
              {item.k}
            </div>
            <div
              className="mt-1 truncate font-mono text-xs text-zinc-300"
              title={item.v}
            >
              {item.v}
            </div>
          </div>
        ))}
      </div>

      {/* ── Dynamic Risk Engine (Phase 2 money-shot) ───────────── */}
      <div className="mt-6">
        <RiskThrottle tx={tx} />
      </div>

      {/* ── Portfolio + Transaction ────────────────────────────── */}
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        {/* Portfolio State */}
        <Panel className="lg:col-span-2">
          <SectionLabel icon={Gauge}>Portfolio State · Allocation</SectionLabel>
          <div className="space-y-5">
            {SECTOR_ORDER.map((sector) => {
              const after = portfolio_after[sector] ?? 0;
              const before = portfolio_before[sector] ?? 0;
              const delta = after - before;
              const theme = SECTOR_THEME[sector];
              const Icon = SECTOR_ICON[sector];
              return (
                <div key={sector}>
                  <div className="mb-1.5 flex items-baseline justify-between">
                    <div className="flex items-center gap-2">
                      <Icon size={14} className={theme.text} />
                      <span className="text-sm font-medium text-zinc-200">
                        {sector}
                      </span>
                      {delta !== 0 && (
                        <span
                          className={`font-mono text-[10px] tabular-nums ${
                            delta > 0 ? "text-emerald-400" : "text-rose-400"
                          }`}
                        >
                          {delta > 0 ? "▲" : "▼"} {Math.abs(delta)}
                        </span>
                      )}
                    </div>
                    <span className="font-mono text-sm tabular-nums text-zinc-100">
                      {after}
                      <span className="text-zinc-500">%</span>
                    </span>
                  </div>
                  <div className="relative h-2.5 overflow-hidden rounded-full bg-white/[0.04] ring-1 ring-inset ring-white/[0.04]">
                    {/* Ghost of the prior allocation for context. */}
                    <div
                      className="absolute inset-y-0 left-0 rounded-full bg-white/[0.06]"
                      style={{ width: `${before}%` }}
                    />
                    <div
                      className={`relative h-full rounded-full bg-gradient-to-r ${theme.bar} shadow-[0_0_12px_-1px] transition-all`}
                      style={{ width: `${after}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
          <p className="mt-5 font-mono text-[10px] uppercase tracking-wider text-zinc-600">
            Solid bar = current · faint bar = prior allocation
          </p>
        </Panel>

        {/* Latest Transaction */}
        <Panel>
          <SectionLabel icon={Activity}>Latest Transaction</SectionLabel>

          <div className="flex items-center justify-between gap-2">
            <div className="flex-1 rounded-lg border border-rose-400/20 bg-rose-400/[0.05] px-3 py-3 text-center">
              <div className="font-mono text-[10px] uppercase tracking-widest text-rose-300/70">
                From
              </div>
              <div className="mt-1 text-sm font-semibold text-rose-200">
                {tx.from_sector}
              </div>
            </div>
            <ArrowRight size={18} className="shrink-0 text-zinc-500" />
            <div className="flex-1 rounded-lg border border-emerald-400/20 bg-emerald-400/[0.05] px-3 py-3 text-center">
              <div className="font-mono text-[10px] uppercase tracking-widest text-emerald-300/70">
                To
              </div>
              <div className="mt-1 text-sm font-semibold text-emerald-200">
                {tx.to_sector}
              </div>
            </div>
          </div>

          <div className="mt-5 text-center">
            <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-500">
              Applied Reallocation
            </div>
            <div className="mt-1 bg-gradient-to-r from-emerald-300 to-cyan-300 bg-clip-text font-mono text-5xl font-bold tabular-nums tracking-tight text-transparent">
              {tx.applied_pct}
              <span className="text-2xl text-zinc-500">%</span>
            </div>
          </div>

          <dl className="mt-5 space-y-2 border-t border-white/[0.06] pt-4 font-mono text-xs">
            <div className="flex justify-between">
              <dt className="text-zinc-500">Requested</dt>
              <dd className="tabular-nums text-zinc-300">{tx.requested_pct}%</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-zinc-500">Dynamic Cap</dt>
              <dd className="tabular-nums text-zinc-300">
                {tx.dynamic_cap_pct}%
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-zinc-500">Volatility</dt>
              <dd className="tabular-nums text-zinc-300">
                {tx.market_volatility_score}/10
              </dd>
            </div>
          </dl>

          {tx.capped && (
            <div className="mt-4 flex items-start gap-2 rounded-md border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2">
              <TriangleAlert
                size={14}
                className="mt-0.5 shrink-0 text-amber-400"
              />
              <p className="text-[11px] leading-relaxed text-amber-200/90">
                Order throttled by risk engine — requested{" "}
                <span className="font-mono">{tx.requested_pct}%</span> reduced to{" "}
                <span className="font-mono">{tx.applied_pct}%</span>
                {tx.volatility_capped
                  ? ` (volatility ${tx.market_volatility_score}/10 → ${tx.dynamic_cap_pct}% cap)`
                  : tx.floor_protected
                    ? ` (${tx.floor_pct}% diversification floor)`
                    : ""}
                .
              </p>
            </div>
          )}
        </Panel>
      </div>

      {/* ── Chain of Trust ─────────────────────────────────────── */}
      <Panel className="mt-6 overflow-hidden">
        {/* faint authority glow */}
        <div className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-emerald-500/[0.07] blur-3xl" />

        <SectionLabel icon={Fingerprint}>Chain of Trust</SectionLabel>

        <div
          className={`relative flex flex-col gap-4 rounded-lg border p-4 sm:flex-row sm:items-center ${
            verified
              ? "border-emerald-400/20 bg-emerald-400/[0.03]"
              : "border-amber-400/25 bg-amber-400/[0.04]"
          }`}
        >
          <div className="flex items-center gap-3">
            <div
              className={`grid h-12 w-12 shrink-0 place-items-center rounded-full border ${
                verified
                  ? "border-emerald-400/40 bg-emerald-400/10 shadow-[0_0_20px_-4px_rgba(52,211,153,0.6)]"
                  : "border-amber-400/40 bg-amber-400/10"
              }`}
            >
              <ShieldCheck
                size={24}
                className={verified ? "text-emerald-400" : "text-amber-400"}
              />
            </div>
            <div>
              <div
                className={`flex items-center gap-2 font-mono text-xs font-medium uppercase tracking-wider ${
                  verified ? "text-emerald-300" : "text-amber-300"
                }`}
              >
                {verified ? "Chain Integrity Verified" : "Unverified"}
                {verified && (
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
                )}
              </div>
              <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-500">
                Oracle → Analyst → Portfolio · SHA-256
              </div>
              {trust.approval?.status === "APPROVED" && (
                <div className="mt-2 inline-flex items-center gap-1.5 rounded-md border border-sky-400/30 bg-sky-400/[0.08] px-2 py-1 font-mono text-[10px] font-medium uppercase tracking-wider text-sky-200">
                  <UserCheck size={12} />
                  Human approved
                  {trust.approval.by ? ` · ${trust.approval.by}` : ""}
                </div>
              )}
            </div>
          </div>
          {/* The three signed hops of the chain, re-verified by the executor. */}
          <div className="grid min-w-0 flex-1 gap-1.5">
            {[
              { label: "Oracle", id: trust.oracle_payload_id },
              { label: "Analyst", id: trust.analyst_payload_id },
              { label: "Portfolio", id: payload.payload_id },
            ].map((hop) => (
              <div key={hop.label} className="flex items-center gap-2">
                <span className="w-16 shrink-0 font-mono text-[9px] uppercase tracking-[0.2em] text-zinc-500">
                  {hop.label}
                </span>
                <code
                  className="min-w-0 flex-1 truncate rounded-md border border-white/[0.06] bg-black/40 px-2.5 py-1.5 font-mono text-[10px] text-emerald-200/80"
                  title={hop.id}
                >
                  {hop.id ?? "—"}
                </code>
              </div>
            ))}
          </div>
        </div>

        <div className="mt-5 grid gap-4 sm:grid-cols-[1fr_auto]">
          <div className="relative rounded-lg border border-white/[0.06] bg-black/20 p-4">
            <Quote
              size={18}
              className="absolute -left-1.5 -top-1.5 rotate-180 text-emerald-400/30"
              fill="currentColor"
            />
            <div className="mb-2 font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-500">
              Analyst Justification
            </div>
            <p className="text-[15px] leading-relaxed text-zinc-200">
              {trust.analyst_justification}
            </p>
          </div>
          <div className="flex flex-row gap-4 sm:flex-col sm:justify-center sm:gap-3 sm:border-l sm:border-white/[0.06] sm:pl-4">
            <div>
              <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-500">
                Source
              </div>
              <div className="mt-0.5 font-mono text-xs text-zinc-300">
                {trust.analyst_agent}
              </div>
            </div>
            <div>
              <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-zinc-500">
                Signed
              </div>
              <div className="mt-0.5 font-mono text-xs text-zinc-300">
                {trust.analyst_timestamp
                  ? formatTimestamp(trust.analyst_timestamp)
                  : "—"}
              </div>
            </div>
          </div>
        </div>
      </Panel>

      <footer className="mt-8 text-center font-mono text-[10px] uppercase tracking-[0.3em] text-zinc-700">
        Axiom Terminal · Live execution log · {payload.agent}
      </footer>
    </main>
  );
}
