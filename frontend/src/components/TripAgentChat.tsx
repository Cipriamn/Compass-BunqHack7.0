import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getChecklist, getMessages, sendChat } from "../api/agent";
import type { AgentMessage, Checklist, Trip } from "../types";
import UploadDropzone from "./UploadDropzone";

interface Props {
  tripId: number;
  /** Render inside a modal (no outer card chrome, take full height). */
  embedded?: boolean;
  onTripUpdated?: (trip: Trip) => void;
  onChecklistUpdated?: (checklist: Checklist) => void;
}

/**
 * Conversational chat panel for the trip planner agent.
 *
 * Text input is **always enabled** — every turn is valid input, whether
 * or not the checklist is complete. Users can also drop in files/
 * screenshots which get fed through the same extractors as text.
 */
export default function TripAgentChat({
  tripId,
  embedded = false,
  onTripUpdated,
  onChecklistUpdated,
}: Props) {
  const queryClient = useQueryClient();
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const messagesRef = useRef<HTMLDivElement>(null);

  const messagesQuery = useQuery({
    queryKey: ["trip", tripId, "messages"],
    queryFn: () => getMessages(tripId),
  });

  const messages: AgentMessage[] = messagesQuery.data ?? [];

  useEffect(() => {
    messagesRef.current?.scrollTo({
      top: messagesRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [messages.length, pending]);

  const suggestions = useMemo(
    () => [
      "Can I afford a €60 dinner tonight?",
      "How much can I spend today?",
      "Move €30 from Shopping to Food.",
      "Add a planned museum ticket for €25.",
    ],
    [],
  );

  const send = async () => {
    if (!message.trim() && files.length === 0) return;
    setPending(true);
    setError(null);
    try {
      const response = await sendChat(tripId, message, files);
      onTripUpdated?.(response.trip);
      onChecklistUpdated?.(response.checklist);
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "messages"] });
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "checklist"] });
      setMessage("");
      setFiles([]);
    } catch {
      setError("Something went wrong. Is the backend running?");
    } finally {
      setPending(false);
    }
  };

  const shell = embedded
    ? "flex flex-col h-full"
    : "card flex flex-col h-full min-h-[540px]";

  return (
    <div className={shell}>
      {!embedded && (
        <div className="flex items-center justify-between mb-3">
          <h3 className="font-semibold">Trip agent</h3>
          <button
            className="text-xs text-bunq/60 hover:text-bunq"
            onClick={() => getChecklist(tripId).then((c) => onChecklistUpdated?.(c))}
          >
            refresh
          </button>
        </div>
      )}
      <div ref={messagesRef} className="flex-1 min-h-0 overflow-y-auto px-5 py-4 space-y-3">
        {messagesQuery.isLoading && (
          <div className="text-sm text-bunq/60">Loading conversation…</div>
        )}
        {messages.length === 0 && !messagesQuery.isLoading && (
          <div className="text-sm text-bunq/60">
            Tell me about the trip — destination, dates, budget, who you're with — in any
            order. You can also drop in a flight screenshot, hotel booking, or receipt.
          </div>
        )}
        {messages.map((m) => (
          <MessageBubble key={m.id} message={m} />
        ))}
        {pending && (
          <div className="text-xs text-bunq/60 italic">agent is thinking…</div>
        )}
      </div>

      <div className="px-5 py-3 border-t border-bunq-soft space-y-2 bg-bunq-warm/40">
        <div className="flex flex-wrap gap-1.5">
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              className="text-xs rounded-full border border-bunq-soft bg-white px-2 py-0.5 text-bunq/70 hover:bg-bunq-soft"
              onClick={() => setMessage(s)}
            >
              {s}
            </button>
          ))}
        </div>
        <UploadDropzone onFiles={(f) => setFiles((curr) => [...curr, ...f])} disabled={pending} />
        {files.length > 0 && (
          <ul className="text-xs text-bunq/70 space-y-0.5">
            {files.map((f, i) => (
              <li key={i} className="flex justify-between">
                <span>📎 {f.name}</span>
                <button
                  type="button"
                  onClick={() => setFiles((curr) => curr.filter((_, idx) => idx !== i))}
                  className="text-bunq-danger"
                >
                  remove
                </button>
              </li>
            ))}
          </ul>
        )}
        {error && <div className="text-xs text-bunq-danger">{error}</div>}
        <div className="flex gap-2">
          <textarea
            className="input resize-none flex-1"
            rows={2}
            placeholder="Type anything — the agent reads free text and files."
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                send();
              }
            }}
          />
          <button className="btn-primary" onClick={send} disabled={pending}>
            {pending ? "…" : "Send"}
          </button>
        </div>
        <div className="text-[10px] text-bunq/40 text-right">
          Cmd/Ctrl + Enter to send
        </div>
      </div>
    </div>
  );
}

function MessageBubble({ message }: { message: AgentMessage }) {
  const isUser = message.role === "user";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[80%] rounded-2xl px-4 py-2 text-sm whitespace-pre-wrap ${
          isUser
            ? "bg-bunq text-white rounded-br-sm"
            : "bg-bunq-soft text-bunq rounded-bl-sm"
        }`}
      >
        {message.content}
      </div>
    </div>
  );
}
