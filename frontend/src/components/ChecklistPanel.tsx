import type { Checklist, ChecklistItem } from "../types";

interface Props {
  checklist: Checklist;
}

const statusIcon: Record<string, string> = {
  answered: "✓",
  pending: "○",
  skipped: "–",
};

const statusBg: Record<string, string> = {
  answered: "bg-bunq-accent/10 border-bunq-accent/30 text-bunq-accent",
  pending: "bg-bunq-soft border-bunq-soft text-bunq/50",
  skipped: "bg-bunq-soft border-bunq-soft text-bunq/30 line-through",
};

// Items whose values match well-known defaults — shown with an "auto" badge
// so the user knows these were filled automatically, not extracted from their input.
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
  const hasAuto = checklist.items.some((i) => i.status === "answered" && isAutoDefault(i));

  return (
    <div className="card">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-3">
          <h3 className="font-semibold">Planning checklist</h3>
          <span className="chip">
            {answered}/{total}
          </span>
        </div>
        <div className="w-40 h-1.5 rounded-full bg-bunq-soft overflow-hidden">
          <div
            className="h-full bg-bunq-accent transition-all duration-500"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>
      <ul className="flex flex-wrap gap-2">
        {checklist.items.map((item) => {
          const auto = item.status === "answered" && isAutoDefault(item);
          return (
            <li
              key={item.id}
              className={`flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs ${statusBg[item.status]}`}
              title={
                auto
                  ? `Auto-set to default (${item.value}). Tell the agent to change it.`
                  : item.value || undefined
              }
            >
              <span className="leading-none">{statusIcon[item.status] || "○"}</span>
              <span className="font-medium">{item.label}</span>
              {item.value && (
                <span className="text-bunq/60 truncate max-w-[160px]">· {item.value}</span>
              )}
              {auto && (
                <span className="text-[10px] bg-bunq/10 text-bunq/50 rounded px-1 py-0.5 ml-0.5">
                  auto
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {hasAuto && (
        <p className="text-xs text-bunq/40 mt-3">
          Items marked{" "}
          <span className="bg-bunq/10 rounded px-1 py-0.5">auto</span>{" "}
          use sensible defaults — hover to see the value, or tell the agent to change it.
        </p>
      )}
    </div>
  );
}
