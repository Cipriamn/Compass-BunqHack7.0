import { PropsWithChildren, useEffect, useState } from "react";
import { apiGet } from "../api/client";

interface Health {
  ok: boolean;
  bunq_mode: "mock" | "real";
  agent_provider: string;
  environment: string;
}

export default function Layout({ children }: PropsWithChildren) {
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    apiGet<Health>("/api/health")
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const goHome = () => {
    window.location.hash = "";
  };

  return (
    <div className="min-h-full">
      <header className="bg-white border-b border-bunq-soft">
        <div className="max-w-6xl mx-auto px-6 py-4 flex items-center justify-between">
          <button onClick={goHome} className="flex items-center gap-2 font-semibold text-lg">
            <span className="text-xl">✈️</span>
            <span>bunq Trip Planner</span>
          </button>
          {health ? (
            <div className="flex items-center gap-2 text-xs text-bunq/70">
              <span className="chip">
                bunq: {health.bunq_mode === "real" ? "sandbox" : "mock"}
              </span>
              <span className="chip">agent: {health.agent_provider}</span>
            </div>
          ) : (
            <span className="chip text-bunq-danger">backend unreachable</span>
          )}
        </div>
      </header>
      <main className="max-w-6xl mx-auto px-6 py-6">{children}</main>
      <footer className="max-w-6xl mx-auto px-6 py-6 text-xs text-bunq/60">
        Hackathon prototype. Read-only bunq integration. No payments are executed.
      </footer>
    </div>
  );
}
