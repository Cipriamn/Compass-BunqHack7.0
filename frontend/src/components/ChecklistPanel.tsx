import { CheckCircle2, MinusCircle, Circle } from "lucide-react";
import type { Checklist, ChecklistItem } from "../types";

interface Props {
  checklist: Checklist;
}

const DEFAULT_VALUES: Record<string, string[]> = {
  spending_style: ["balanced"],
  emergency_buffer: ["10%"],
  companions: ["1"],
};

// Vivid RGB palette — cycles per answered item position
const PALETTE = [
  { color: "#CCFF00", bg: "rgba(204,255,0,0.18)",   border: "rgba(204,255,0,0.55)"   }, // acid green
  { color: "#FF2DF7", bg: "rgba(255,45,247,0.18)",  border: "rgba(255,45,247,0.55)"  }, // neon magenta
  { color: "#00D4FF", bg: "rgba(0,212,255,0.18)",   border: "rgba(0,212,255,0.55)"   }, // electric cyan
  { color: "#FFE600", bg: "rgba(255,230,0,0.18)",   border: "rgba(255,230,0,0.55)"   }, // vivid yellow
  { color: "#BF5FFF", bg: "rgba(191,95,255,0.18)",  border: "rgba(191,95,255,0.55)"  }, // neon violet
  { color: "#00FFA3", bg: "rgba(0,255,163,0.18)",   border: "rgba(0,255,163,0.55)"   }, // neon mint
  { color: "#FF6B00", bg: "rgba(255,107,0,0.18)",   border: "rgba(255,107,0,0.55)"   }, // neon orange
  { color: "#FF2D6B", bg: "rgba(255,45,107,0.18)",  border: "rgba(255,45,107,0.55)"  }, // hot red-pink
];

function isAutoDefault(item: ChecklistItem): boolean {
  const defaults = DEFAULT_VALUES[item.id];
  if (!defaults || !item.value) return false;
  return defaults.some((d) => item.value?.toLowerCase().startsWith(d.toLowerCase()));
}

export default function ChecklistPanel({ checklist }: Props) {
  const answered = checklist.items.filter((i) => i.status === "answered").length;
  const total = checklist.items.length || 0;
  const pct = total > 0 ? Math.round((answered / total) * 100) : 0;
  const allDone = answered === total && total > 0;

  // Assign palette slots only to answered items, in order
  let answeredIdx = 0;

  return (
    <div className="px-6 pt-4 pb-2">
      <div className="flex items-center justify-between mb-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
            Planning checklist
          </span>
          <span className="text-[11px] text-white/30">
            {answered}/{total}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {allDone && (
            <span className="text-[11px] text-bunq-green font-semibold flex items-center gap-1">
              All set <CheckCircle2 className="h-3 w-3" aria-hidden />
            </span>
          )}
          {/* Progress bar segments — each answered item gets its palette color */}
          <div className="w-32 h-1 rounded-full bg-white/[0.08] overflow-hidden flex">
            {answered > 0 ? (
              checklist.items
                .filter((i) => i.status === "answered")
                .map((_, i) => (
                  <div
                    key={i}
                    className="h-full flex-1 transition-all duration-500"
                    style={{ backgroundColor: PALETTE[i % PALETTE.length].color }}
                  />
                ))
            ) : null}
          </div>
        </div>
      </div>
      <ul className="flex flex-wrap gap-1.5">
        {checklist.items.map((item) => {
          const auto = item.status === "answered" && isAutoDefault(item);
          const isDone = item.status === "answered";
          const palette = isDone ? PALETTE[answeredIdx++ % PALETTE.length] : null;

          return (
            <li
              key={item.id}
              title={
                auto
                  ? `Auto-set to default (${item.value}). Tell the agent to change it.`
                  : item.value || undefined
              }
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors ${
                !palette
                  ? item.status === "skipped"
                    ? "bg-white/[0.04] border-white/[0.06] text-white/20 line-through"
                    : "bg-white/[0.04] border-white/[0.06] text-white/40"
                  : ""
              }`}
              style={
                palette
                  ? { backgroundColor: palette.bg, borderColor: palette.border, color: palette.color }
                  : undefined
              }
            >
              {isDone ? (
                <CheckCircle2 className="h-3 w-3 flex-shrink-0" aria-hidden />
              ) : item.status === "skipped" ? (
                <MinusCircle className="h-3 w-3 flex-shrink-0" aria-hidden />
              ) : (
                <Circle className="h-3 w-3 flex-shrink-0" aria-hidden />
              )}
              <span className="font-medium">{item.label}</span>
              {item.value && (
                <span className="truncate max-w-[140px] opacity-70">· {item.value}</span>
              )}
              {auto && (
                <span className="text-[9px] bg-white/10 text-white/30 rounded px-1 py-0.5">
                  auto
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
