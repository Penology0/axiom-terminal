import { ArrowRight, Gauge, Layers, ShieldCheck, Zap } from "lucide-react";
import {
  TIER_THEME,
  volatilityTier,
  type AxiomTransaction,
} from "@/lib/axiom";

/**
 * Dynamic Risk Throttle — the Phase 2 money-shot.
 *
 * Visualises the full sizing pipeline in one glance:
 *   Analyst Requested → [Volatility] → Dynamic Cap → Floor → Applied
 *
 * It surfaces the five Phase-2 telemetry fields and dramatises the core thesis:
 * the AI *proposes* a trade size, but a deterministic, volatility-aware risk
 * engine *disposes* — throttling the order whenever volatility spikes or the
 * diversification floor would be breached.
 */
export default function RiskThrottle({ tx }: { tx: AxiomTransaction }) {
  const vol = tx.market_volatility_score ?? 5;
  const tier = volatilityTier(vol);
  const theme = TIER_THEME[tier];

  // Scale the throttle bar against the largest relevant magnitude so the
  // requested → applied compression is visually honest.
  const scale = Math.max(tx.requested_pct, tx.dynamic_cap_pct, tx.applied_pct, 1);
  const pct = (n: number) => `${(n / scale) * 100}%`;

  return (
    <section
      className={`relative overflow-hidden rounded-xl border ${theme.border} bg-white/[0.015] p-5 backdrop-blur-sm sm:p-6`}
    >
      {/* tier glow */}
      <div
        className={`pointer-events-none absolute -right-20 -top-20 h-56 w-56 rounded-full ${theme.bg} blur-3xl`}
      />

      <div className="mb-5 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <Gauge size={15} className={theme.text} />
          <h2 className="font-mono text-[11px] font-medium uppercase tracking-[0.25em] text-zinc-400">
            Dynamic Risk Engine
          </h2>
        </div>
        <span
          className={`rounded-md border ${theme.border} ${theme.bg} px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-[0.2em] ${theme.text}`}
        >
          {theme.label}
        </span>
      </div>

      {/* ── Volatility meter ─────────────────────────────────────── */}
      <div className="mb-6 flex items-center gap-4">
        <div className="flex items-baseline gap-1">
          <span className={`font-mono text-4xl font-bold tabular-nums ${theme.text}`}>
            {vol}
          </span>
          <span className="font-mono text-sm text-zinc-600">/10</span>
        </div>
        <div className="flex flex-1 gap-1" aria-label={`Market volatility ${vol} of 10`}>
          {Array.from({ length: 10 }, (_, i) => (
            <div
              key={i}
              className={
                i < vol
                  ? `h-6 flex-1 rounded-sm bg-gradient-to-t ${theme.bar}`
                  : "h-6 flex-1 rounded-sm bg-white/[0.04] ring-1 ring-inset ring-white/[0.04]"
              }
            />
          ))}
        </div>
      </div>

      {/* ── Waterfall stages ─────────────────────────────────────── */}
      <div className="flex items-stretch gap-2">
        <Stage label="Requested" value={tx.requested_pct} tone="neutral" />
        <Sep />
        <Stage
          label="Dynamic Cap"
          value={tx.dynamic_cap_pct}
          tone={tx.volatility_capped ? "throttle" : "muted"}
          tierText={theme.text}
        />
        <Sep />
        <Stage
          label="Floor"
          value={tx.floor_pct}
          tone={tx.floor_protected ? "throttle" : "muted"}
          suffix="min"
        />
        <Sep />
        <Stage label="Applied" value={tx.applied_pct} tone="applied" />
      </div>

      {/* ── Throttle bar: requested (ghost) vs applied (solid) ───── */}
      <div className="mt-6">
        <div className="relative h-3 overflow-hidden rounded-full bg-white/[0.04] ring-1 ring-inset ring-white/[0.05]">
          {/* requested envelope */}
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-white/[0.07]"
            style={{ width: pct(tx.requested_pct) }}
          />
          {/* applied (what the engine actually let through) */}
          <div
            className={`absolute inset-y-0 left-0 rounded-full bg-gradient-to-r ${theme.bar}`}
            style={{ width: pct(tx.applied_pct) }}
          />
          {/* dynamic-cap marker */}
          <div
            className="absolute inset-y-0 w-px bg-white/50"
            style={{ left: pct(tx.dynamic_cap_pct) }}
            title={`Dynamic cap ${tx.dynamic_cap_pct}%`}
          />
        </div>
        <div className="mt-1.5 flex justify-between font-mono text-[10px] uppercase tracking-wider text-zinc-600">
          <span>Applied {tx.applied_pct}%</span>
          <span>Requested {tx.requested_pct}%</span>
        </div>
      </div>

      {/* ── Active throttle flags ────────────────────────────────── */}
      <div className="mt-5 flex flex-wrap gap-2">
        <FlagChip
          active={tx.volatility_capped}
          icon={<Zap size={13} />}
          on="Volatility-capped"
          off="Volatility cap clear"
          activeClass="border-rose-400/30 bg-rose-400/[0.08] text-rose-200"
        />
        <FlagChip
          active={tx.floor_protected}
          icon={<ShieldCheck size={13} />}
          on="Floor-protected"
          off="Floor clear"
          activeClass="border-sky-400/30 bg-sky-400/[0.08] text-sky-200"
        />
        <FlagChip
          active={tx.exposure_capped ?? false}
          icon={<Layers size={13} />}
          on="Exposure-capped"
          off="Exposure clear"
          activeClass="border-amber-400/30 bg-amber-400/[0.08] text-amber-200"
        />
      </div>

      {/* ── Cumulative session exposure ──────────────────────────── */}
      {tx.session_cap_pct != null && (
        <div className="mt-4">
          <div className="mb-1 flex items-center justify-between font-mono text-[10px] uppercase tracking-wider text-zinc-500">
            <span>Session exposure</span>
            <span className="tabular-nums text-zinc-400">
              {tx.session_exposure_pct ?? 0}% / {tx.session_cap_pct}% cap
            </span>
          </div>
          <div className="relative h-1.5 overflow-hidden rounded-full bg-white/[0.04] ring-1 ring-inset ring-white/[0.05]">
            <div
              className={`absolute inset-y-0 left-0 rounded-full ${
                tx.exposure_capped
                  ? "bg-gradient-to-r from-amber-400 to-orange-500"
                  : "bg-gradient-to-r from-zinc-500 to-zinc-400"
              }`}
              style={{
                width: `${Math.min(
                  100,
                  ((tx.session_exposure_pct ?? 0) / tx.session_cap_pct) * 100,
                )}%`,
              }}
            />
          </div>
        </div>
      )}

      <p className="mt-4 font-mono text-[10px] leading-relaxed text-zinc-600">
        AI proposed {tx.requested_pct}% · engine executed {tx.applied_pct}%
        {tx.volatility_capped || tx.floor_protected
          ? " — order throttled by the risk engine"
          : " — within all risk limits"}
        .
      </p>
    </section>
  );
}

function Sep() {
  return (
    <div className="flex items-center">
      <ArrowRight size={16} className="shrink-0 text-zinc-600" />
    </div>
  );
}

type Tone = "neutral" | "muted" | "throttle" | "applied";

function Stage({
  label,
  value,
  tone,
  suffix,
  tierText,
}: {
  label: string;
  value: number;
  tone: Tone;
  suffix?: string;
  tierText?: string;
}) {
  const box =
    tone === "applied"
      ? "border-emerald-400/30 bg-emerald-400/[0.06]"
      : tone === "throttle"
        ? "border-white/15 bg-white/[0.05]"
        : "border-white/[0.06] bg-black/20";
  const numCls =
    tone === "applied"
      ? "text-emerald-200"
      : tone === "throttle"
        ? tierText ?? "text-zinc-100"
        : tone === "muted"
          ? "text-zinc-500"
          : "text-zinc-200";

  return (
    <div className={`flex-1 rounded-lg border ${box} px-2 py-3 text-center`}>
      <div className="font-mono text-[9px] uppercase tracking-[0.15em] text-zinc-500">
        {label}
      </div>
      <div className={`mt-1 font-mono text-lg font-semibold tabular-nums ${numCls}`}>
        {value}
        <span className="text-xs text-zinc-600">%</span>
      </div>
      {suffix && (
        <div className="font-mono text-[8px] uppercase tracking-widest text-zinc-600">
          {suffix}
        </div>
      )}
    </div>
  );
}

function FlagChip({
  active,
  icon,
  on,
  off,
  activeClass,
}: {
  active: boolean;
  icon: React.ReactNode;
  on: string;
  off: string;
  activeClass: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[10px] font-medium uppercase tracking-wider ${
        active
          ? activeClass
          : "border-white/[0.06] bg-white/[0.02] text-zinc-600"
      }`}
    >
      {icon}
      {active ? on : off}
    </span>
  );
}
