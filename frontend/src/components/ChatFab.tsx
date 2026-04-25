import { MessageCircle } from "lucide-react";

interface Props {
  onClick: () => void;
  hasUnread?: boolean;
  label?: string;
}

export default function ChatFab({ onClick, hasUnread, label = "Ask the agent" }: Props) {
  return (
    <button
      onClick={onClick}
      className="fixed bottom-6 right-6 z-30 bg-black text-white border border-white/15 rounded-full shadow-lg shadow-black/40 px-5 py-3 flex items-center gap-2 hover:bg-zinc-900 transition focus:outline-none focus:ring-4 focus:ring-white/20"
      aria-label={label}
    >
      <MessageCircle className="h-5 w-5" aria-hidden />
      <span className="font-medium text-sm hidden sm:inline">{label}</span>
      {hasUnread && (
        <span className="absolute -top-1 -right-1 w-3 h-3 rounded-full bg-bunq-green border-2 border-black" />
      )}
    </button>
  );
}
