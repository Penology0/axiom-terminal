"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { RefreshCw } from "lucide-react";

/**
 * Periodically re-runs the server component so the dashboard reflects new
 * writes to axiom_state.json without a manual reload. Also exposes a manual
 * "sync" control. Purely presentational state lives here; the data itself is
 * always re-read on the server.
 */
export default function LiveRefresh({
  intervalMs = 15000,
}: {
  intervalMs?: number;
}) {
  const router = useRouter();
  const [syncing, setSyncing] = useState(false);
  const [secondsAgo, setSecondsAgo] = useState(0);
  const tick = useRef(0);

  function sync() {
    setSyncing(true);
    tick.current = 0;
    setSecondsAgo(0);
    router.refresh();
    // Brief spin so the manual action registers visually.
    setTimeout(() => setSyncing(false), 600);
  }

  useEffect(() => {
    const id = setInterval(() => {
      tick.current += 1;
      setSecondsAgo(tick.current);
      if (tick.current * 1000 >= intervalMs) {
        tick.current = 0;
        router.refresh();
      }
    }, 1000);
    return () => clearInterval(id);
  }, [intervalMs, router]);

  return (
    <button
      onClick={sync}
      className="group flex items-center gap-2 rounded-md border border-emerald-400/20 bg-emerald-400/5 px-3 py-1.5 font-mono text-xs text-emerald-300/90 transition-colors hover:border-emerald-400/40 hover:bg-emerald-400/10"
      title="Re-sync with axiom_state.json"
    >
      <RefreshCw
        size={13}
        className={syncing ? "animate-spin" : "transition-transform group-hover:rotate-90"}
      />
      <span className="tabular-nums">synced {secondsAgo}s ago</span>
    </button>
  );
}
