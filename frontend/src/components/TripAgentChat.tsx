import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getChecklist, getMessages, sendChat } from "../api/agent";
import type { AgentMessage, Checklist, Trip } from "../types";
import UploadDropzone from "./UploadDropzone";

function MicIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3z"/>
      <path d="M17 11c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08c3.39-.49 6-3.39 6-6.92h-2z"/>
    </svg>
  );
}

function StopIcon() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
      <path d="M6 6h12v12H6z"/>
    </svg>
  );
}

interface Props {
  tripId: number;
  embedded?: boolean;
  onTripUpdated?: (trip: Trip) => void;
  onChecklistUpdated?: (checklist: Checklist) => void;
}

interface ExtractedFacts {
  destination?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  total_budget?: string | null;
  currency?: string | null;
  companions?: number | null;
  spending_style?: string | null;
}

function parseBlueprint(message: AgentMessage): ExtractedFacts | null {
  if (!message.extracted_json || message.role !== "assistant") return null;
  try {
    const parsed = JSON.parse(message.extracted_json);
    const facts: ExtractedFacts = parsed?.facts ?? {};
    if (!facts.destination && !facts.total_budget) return null;
    return facts;
  } catch {
    return null;
  }
}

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
  const [isRecording, setIsRecording] = useState(false);
  const [recordingError, setRecordingError] = useState<string | null>(null);
  const messagesRef = useRef<HTMLDivElement>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);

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
      "Move €30 from Shopping to Food.",
      "Add a planned museum ticket for €25.",
    ],
    [],
  );

  const startRecording = async () => {
    setRecordingError(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setRecordingError("Microphone not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/ogg";
      const recorder = new MediaRecorder(stream, { mimeType });
      mediaRecorderRef.current = recorder;
      audioChunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };

      recorder.onstop = () => {
        const blob = new Blob(audioChunksRef.current, { type: mimeType });
        const ext = mimeType === "audio/webm" ? "webm" : "ogg";
        const file = new File([blob], `voice_recording.${ext}`, { type: mimeType });
        setFiles((curr) => [...curr, file]);
        stream.getTracks().forEach((t) => t.stop());
      };

      recorder.start();
      setIsRecording(true);
    } catch {
      setRecordingError("Microphone access denied.");
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current?.state === "recording") {
      mediaRecorderRef.current.stop();
    }
    setIsRecording(false);
  };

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

  return (
    <div className="flex flex-col h-full bg-bunq-warm">
      {/* Message list */}
      <div
        ref={messagesRef}
        className="flex-1 min-h-0 overflow-y-auto px-5 py-6 space-y-4"
      >
        {messagesQuery.isLoading && (
          <div className="text-sm text-white/30 text-center">Loading…</div>
        )}
        {messages.length === 0 && !messagesQuery.isLoading && (
          <div className="text-sm text-white/40 text-center py-8 max-w-xs mx-auto">
            Tell me about the trip — destination, dates, budget, who you're travelling with.
            You can also drop in a flight or hotel screenshot.
          </div>
        )}
        {messages.map((m) => (
          <MessageBubble key={m.id} message={m} />
        ))}
        {pending && (
          <div className="flex justify-start">
            <div className="bg-bunq-soft border border-white/[0.08] rounded-2xl rounded-bl-sm px-4 py-2.5 text-sm text-white/50">
              <span className="animate-pulse">Thinking…</span>
            </div>
          </div>
        )}
      </div>

      {/* Input area */}
      <div className="border-t border-white/[0.08] px-4 py-3 space-y-2 bg-bunq-soft/50">
        {/* Quick suggestions */}
        <div className="flex flex-wrap gap-1.5">
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              className="text-xs rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-white/50 hover:text-white hover:border-white/20 transition-colors"
              onClick={() => setMessage(s)}
            >
              {s}
            </button>
          ))}
        </div>

        <UploadDropzone onFiles={(f) => setFiles((curr) => [...curr, ...f])} disabled={pending} />

        {files.length > 0 && (
          <ul className="text-xs text-white/50 space-y-0.5">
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
        {recordingError && <div className="text-xs text-bunq-danger">{recordingError}</div>}

        {isRecording && (
          <div className="flex items-center gap-2 text-xs text-red-400">
            <span className="inline-block w-2 h-2 rounded-full bg-red-500 animate-pulse" />
            Recording… tap stop when done
          </div>
        )}

        <div className="flex gap-2">
          <textarea
            className="input resize-none flex-1 text-sm"
            rows={2}
            placeholder="Type anything — destination, dates, budget…"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                send();
              }
            }}
          />
          <div className="flex flex-col gap-2 self-end">
            <button
              type="button"
              title={isRecording ? "Stop recording" : "Record voice message"}
              className={`flex items-center justify-center w-10 h-10 rounded-xl border transition-colors ${
                isRecording
                  ? "bg-red-500/20 border-red-500/60 text-red-400 hover:bg-red-500/30"
                  : "bg-white/[0.04] border-white/10 text-white/50 hover:text-white hover:border-white/20"
              }`}
              onClick={isRecording ? stopRecording : startRecording}
              disabled={pending}
            >
              {isRecording ? <StopIcon /> : <MicIcon />}
            </button>
            <button
              className="btn-primary px-5 py-2.5 text-sm"
              onClick={send}
              disabled={pending || isRecording}
            >
              {pending ? "…" : "Send"}
            </button>
          </div>
        </div>
        <div className="text-[10px] text-white/20 text-right">Cmd/Ctrl + Enter to send</div>
      </div>
    </div>
  );
}

function MessageBubble({ message }: { message: AgentMessage }) {
  const isUser = message.role === "user";
  const blueprint = parseBlueprint(message);

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="max-w-[78%] bg-bunq-surface-high border border-white/[0.08] rounded-2xl rounded-br-sm px-4 py-2.5 text-sm text-white whitespace-pre-wrap">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-start flex-col gap-2 max-w-[85%]">
      {/* Text reply */}
      <div className="bg-bunq-soft border border-white/[0.08] rounded-2xl rounded-bl-sm px-4 py-2.5 text-sm text-white/90 whitespace-pre-wrap">
        {message.content}
      </div>

      {/* Trip Blueprint card — shown when facts were extracted */}
      {blueprint && <BlueprintCard facts={blueprint} />}
    </div>
  );
}

function BlueprintCard({ facts }: { facts: ExtractedFacts }) {
  const priorities = [
    facts.destination && { label: "Culinary Experiences", rank: 1 },
    facts.total_budget && { label: "Budget Management", rank: 2 },
    facts.spending_style && { label: `${capitalize(facts.spending_style ?? "")} Style`, rank: 3 },
  ].filter(Boolean) as Array<{ label: string; rank: number }>;

  return (
    <div className="rounded-xl border border-bunq-accent/40 bg-bunq-soft p-4 space-y-3">
      <div className="font-bold text-white text-base">Trip Blueprint</div>

      <div className="grid grid-cols-2 gap-3 text-xs">
        {facts.destination && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Destination</div>
            <div className="text-white font-semibold flex items-center gap-1">
              <span>📍</span> {facts.destination}
            </div>
          </div>
        )}
        {facts.start_date && facts.end_date && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Duration</div>
            <div className="text-white font-semibold flex items-center gap-1">
              <span>📅</span>{" "}
              {Math.ceil(
                (new Date(facts.end_date).getTime() - new Date(facts.start_date).getTime()) /
                  (1000 * 60 * 60 * 24),
              )}{" "}
              Days
            </div>
          </div>
        )}
        {facts.total_budget && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Budget Allocation</div>
            <div className="text-bunq-green font-bold text-sm flex items-center gap-1">
              <span>💳</span> {facts.total_budget} {facts.currency ?? "EUR"}
            </div>
          </div>
        )}
        {facts.companions && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Travellers</div>
            <div className="text-white font-semibold">
              {facts.companions === 1 ? "Solo" : `${facts.companions} people`}
            </div>
          </div>
        )}
      </div>

      {priorities.length > 0 && (
        <div>
          <div className="text-white/40 uppercase tracking-wide text-xs mb-1.5">
            Priorities Ranked
          </div>
          <div className="space-y-1.5">
            {priorities.map((p) => (
              <div
                key={p.rank}
                className="flex items-center gap-2.5 bg-bunq-surface-high rounded-lg px-3 py-2 text-sm"
              >
                <span className="w-5 h-5 rounded bg-bunq-accent/20 text-bunq-accent text-xs font-bold flex items-center justify-center flex-shrink-0">
                  {p.rank}
                </span>
                <span className="text-white">{p.label}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
