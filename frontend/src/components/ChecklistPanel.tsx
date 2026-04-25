import type { Checklist, ChecklistItem } from "../types";

interface Props {
  checklist: Checklist;
}

const DEFAULT_VALUES: Record<string, string[]> = {
  spending_style: ["balanced"],
  emergency_buffer: ["10%"],
  companions: ["1"],
};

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
            <span className="text-[11px] text-bunq-green font-semibold">All set ✓</span>
          )}
          <div className="w-32 h-1 rounded-full bg-white/[0.08] overflow-hidden">
            <div
              className="h-full rounded-full transition-all duration-500"
              style={{
                width: `${pct}%`,
                backgroundColor: allDone ? "#40BF4A" : "#FF6A00",
              }}
            />
          </div>
        </div>
      </div>
      <ul className="flex flex-wrap gap-1.5">
        {checklist.items.map((item) => {
          const auto = item.status === "answered" && isAutoDefault(item);
          const isDone = item.status === "answered";
          return (
            <li
              key={item.id}
              title={
                auto
                  ? `Auto-set to default (${item.value}). Tell the agent to change it.`
                  : item.value || undefined
              }
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors ${
                isDone
                  ? "bg-bunq-accent/10 border-bunq-accent/30 text-bunq-accent"
                  : item.status === "skipped"
                  ? "bg-white/[0.04] border-white/[0.06] text-white/20 line-through"
                  : "bg-white/[0.04] border-white/[0.06] text-white/40"
              }`}
            >
              <span className="text-[10px] leading-none">
                {isDone ? "✓" : item.status === "skipped" ? "–" : "○"}
              </span>
              <span className="font-medium">{item.label}</span>
              {item.value && (
                <span className={`truncate max-w-[140px] ${isDone ? "text-bunq-accent/70" : "text-white/30"}`}>
                  · {item.value}
                </span>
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
