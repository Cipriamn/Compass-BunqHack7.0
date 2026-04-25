import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Calendar,
  CreditCard,
  MapPin,
  Send,
  X,
} from "lucide-react";
import { getMessages, getSuggestions, sendChat } from "../api/agent";
import type { AgentMessage, Checklist, Trip } from "../types";
import { useTripStore } from "../store/useTripStore";
import UploadDropzone from "./UploadDropzone";
import VoiceAttachment from "./VoiceAttachment";
import WaveformVisualizer from "./WaveformVisualizer";
import { fileTypeIcon, isAudioFile, isImageFile } from "../lib/fileIcon";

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


interface Attachment {
  kind: string;
  filename: string;
}

/**
 * The backend appends "[kind: filename]" tokens to user message content
 * for any uploaded files. Pull them out so we can render the message text
 * cleanly and show the attachments as icon chips below the bubble.
 */
function parseUserMessage(content: string): {
  text: string;
  attachments: Attachment[];
} {
  const re = /\s*\[([^:\]]+):\s*([^\]]+)\]/g;
  const attachments: Attachment[] = [];
  let match: RegExpExecArray | null;
  while ((match = re.exec(content)) !== null) {
    attachments.push({ kind: match[1].trim(), filename: match[2].trim() });
  }
  let text = content.replace(re, "").trim();
  if (text === "Uploaded document(s)") text = "";
  return { text, attachments };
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
  // Mirrors the just-sent user text + files so we can render the bubble
  // while the agent is thinking — keeps the chat from looking stale and
  // stops the textbar from showing the old message. Files are kept as
  // File objects (not just filenames) so the optimistic bubble can show
  // real thumbnails / type icons, matching the queued-files row.
  const [optimisticUserMsg, setOptimisticUserMsg] = useState<{
    text: string;
    files: File[];
  } | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isRecording, setIsRecording] = useState(false);
  const [recordingError, setRecordingError] = useState<string | null>(null);
  // Held in state (not just a ref) so WaveformVisualizer re-renders when
  // the stream attaches/detaches.
  const [recordingStream, setRecordingStream] = useState<MediaStream | null>(null);
  const messagesRef = useRef<HTMLDivElement>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const pendingChatMessage = useTripStore((s) => s.pendingChatMessage);
  const setPendingChatMessage = useTripStore((s) => s.setPendingChatMessage);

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

  useEffect(() => {
    if (!pendingChatMessage) return;
    setPendingChatMessage(null);
    const msgToSend = pendingChatMessage;
    setPending(true);
    setError(null);
    sendChat(tripId, msgToSend, [])
      .then((response) => {
        onTripUpdated?.(response.trip);
        onChecklistUpdated?.(response.checklist);
        queryClient.invalidateQueries({ queryKey: ["trip", tripId, "messages"] });
        queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
        queryClient.invalidateQueries({ queryKey: ["trip", tripId, "checklist"] });
        queryClient.invalidateQueries({ queryKey: ["trip", tripId, "suggestions"] });
      })
      .catch(() => setError("Something went wrong. Is the backend running?"))
      .finally(() => setPending(false));
  }, [pendingChatMessage]); // eslint-disable-line react-hooks/exhaustive-deps

  const suggestionsQuery = useQuery({
    queryKey: ["trip", tripId, "suggestions"],
    queryFn: () => getSuggestions(tripId),
    staleTime: 30_000,
  });
  const suggestions: string[] = suggestionsQuery.data?.suggestions ?? [];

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
        setRecordingStream(null);
      };

      recorder.start();
      setIsRecording(true);
      setRecordingStream(stream);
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
    // Snapshot what the user sent so we can render it optimistically while
    // the agent thinks, and restore it into the textbar on error.
    const sentText = message;
    const sentFiles = files;
    setMessage("");
    setFiles([]);
    setOptimisticUserMsg({ text: sentText.trim(), files: sentFiles });
    setPending(true);
    setError(null);
    try {
      const response = await sendChat(tripId, sentText, sentFiles);
      onTripUpdated?.(response.trip);
      onChecklistUpdated?.(response.checklist);
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "messages"] });
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "dashboard"] });
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "checklist"] });
      queryClient.invalidateQueries({ queryKey: ["trip", tripId, "suggestions"] });
    } catch {
      setError("Something went wrong. Is the backend running?");
      // Restore so the user can retry without retyping.
      setMessage(sentText);
      setFiles(sentFiles);
    } finally {
      setOptimisticUserMsg(null);
      setPending(false);
    }
  };

  return (
    <div className={embedded ? "flex flex-col h-full" : "flex flex-col h-full glass-chat rounded-2xl"}>
      {/* Message list */}
      <div
        ref={messagesRef}
        className="flex-1 min-h-0 overflow-y-auto px-5 py-6 space-y-4"
      >
        {messagesQuery.isLoading && (
          <div className="text-sm text-white/40 text-center">Loading…</div>
        )}
        {messages.length === 0 && !messagesQuery.isLoading && (
          <div className="text-sm text-white/50 text-center py-8 max-w-xs mx-auto">
            Tell me about the trip — destination, dates, budget, who you're travelling with.
            You can also drop in a flight or hotel screenshot.
          </div>
        )}
        {messages.map((m) => (
          <MessageBubble key={m.id} message={m} />
        ))}
        {pending && optimisticUserMsg && (
          <div className="flex justify-end">
            <div className="flex flex-col items-end gap-1.5 max-w-[78%]">
              {optimisticUserMsg.text && (
                <div className="glass-bubble-user rounded-2xl rounded-br-sm px-4 py-2.5 text-sm text-white whitespace-pre-wrap">
                  {optimisticUserMsg.text}
                </div>
              )}
              {optimisticUserMsg.files.length > 0 && (
                <div className="flex flex-wrap gap-1.5 justify-end">
                  {optimisticUserMsg.files.map((f, i) => (
                    <OptimisticAttachmentChip key={i} file={f} />
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
        {pending && (
          <div className="flex justify-start">
            <div className="glass-bubble-assistant rounded-2xl rounded-bl-sm px-4 py-2.5 text-sm text-white/60">
              <span className="animate-pulse">Thinking…</span>
            </div>
          </div>
        )}
      </div>

      {/* Input area — sits inside the glass shell, separated by a subtle hairline. */}
      <div className="border-t border-white/[0.08] px-4 py-3 space-y-2">
        {/* Quick suggestions */}
        <div className="flex flex-wrap gap-1.5">
          {suggestions.map((s: string) => (
            <button
              key={s}
              type="button"
              className="text-xs rounded-full border border-white/10 bg-white/[0.06] px-2.5 py-1 text-white/70 backdrop-blur-sm hover:text-white hover:border-white/25 hover:bg-white/[0.1] transition-colors"
              onClick={() => setMessage(s)}
            >
              {s}
            </button>
          ))}
        </div>

        {files.length > 0 && (
          <div className="flex flex-wrap items-start gap-2">
            {files.map((f, i) => {
              const remove = () =>
                setFiles((curr) => curr.filter((_, idx) => idx !== i));
              if (isAudioFile(f)) {
                // Audio takes its own row so the waveform has space to render —
                // inside flex-wrap its internal flex-1 collapses to 0 otherwise.
                return (
                  <div key={i} className="w-full">
                    <VoiceAttachment file={f} onRemove={remove} />
                  </div>
                );
              }
              if (isImageFile(f)) {
                return <QueuedImageChip key={i} file={f} onRemove={remove} />;
              }
              return <QueuedFileChip key={i} file={f} onRemove={remove} />;
            })}
          </div>
        )}

        {error && <div className="text-xs text-bunq-danger">{error}</div>}
        {recordingError && <div className="text-xs text-bunq-danger">{recordingError}</div>}

        {isRecording && (
          <div className="flex items-center gap-3 text-xs text-red-300 rounded-xl border border-red-500/30 bg-red-500/[0.07] px-3 py-2">
            <span className="inline-block w-2 h-2 rounded-full bg-red-500 animate-pulse flex-shrink-0" />
            <span className="flex-shrink-0">Recording</span>
            <WaveformVisualizer stream={recordingStream} width={180} height={28} bars={28} />
            <span className="ml-auto text-[10px] text-red-300/70 flex-shrink-0">tap stop when done</span>
          </div>
        )}

        <div className="flex gap-2">
          <textarea
            className="glass-input resize-none flex-1 text-sm"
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
            <UploadDropzone onFiles={(f) => setFiles((curr) => [...curr, ...f])} disabled={pending} />
            <button
              type="button"
              title={isRecording ? "Stop recording" : "Record voice message"}
              className={`flex items-center justify-center w-10 h-10 rounded-xl border backdrop-blur-sm transition-colors ${
                isRecording
                  ? "bg-red-500/20 border-red-500/60 text-red-300 hover:bg-red-500/30"
                  : "bg-white/[0.06] border-white/10 text-white/70 hover:text-white hover:border-white/25 hover:bg-white/[0.1]"
              }`}
              onClick={isRecording ? stopRecording : startRecording}
              disabled={pending}
            >
              {isRecording ? <StopIcon /> : <MicIcon />}
            </button>
            <button
              type="button"
              title="Send"
              aria-label="Send"
              className="flex items-center justify-center w-10 h-10 rounded-xl bg-black text-white border border-white/15 transition-colors hover:bg-zinc-900 active:scale-[0.98] disabled:opacity-40 disabled:cursor-not-allowed"
              onClick={send}
              disabled={pending || isRecording}
            >
              {pending ? (
                <span className="text-xs">…</span>
              ) : (
                <Send className="h-4 w-4" aria-hidden />
              )}
            </button>
          </div>
        </div>
        <div className="text-[10px] text-white/30 text-right">Cmd/Ctrl + Enter to send</div>
      </div>
    </div>
  );
}

function MessageBubble({ message }: { message: AgentMessage }) {
  const isUser = message.role === "user";
  const blueprint = parseBlueprint(message);

  if (isUser) {
    const { text, attachments } = parseUserMessage(message.content);
    return (
      <div className="flex justify-end">
        <div className="flex flex-col items-end gap-1.5 max-w-[78%]">
          {text && (
            <div className="glass-bubble-user rounded-2xl rounded-br-sm px-4 py-2.5 text-sm text-white whitespace-pre-wrap">
              {text}
            </div>
          )}
          {attachments.length > 0 && (
            <div className="flex flex-wrap gap-1.5 justify-end">
              {attachments.map((att, i) => {
                const IconCmp = fileTypeIcon(att.filename, { kind: att.kind });
                return (
                  <span
                    key={i}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.06] px-2 py-1 text-[11px] text-white/80 max-w-[220px]"
                    title={`${att.kind}: ${att.filename}`}
                  >
                    <IconCmp className="h-3.5 w-3.5 flex-shrink-0" aria-hidden />
                    <span className="truncate">{att.filename}</span>
                  </span>
                );
              })}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-start flex-col gap-2 max-w-[85%]">
      {/* Text reply */}
      <div className="glass-bubble-assistant rounded-2xl rounded-bl-sm px-4 py-2.5 text-sm text-white/90 prose prose-invert prose-sm max-w-none prose-p:my-1 prose-ul:my-1 prose-ol:my-1 prose-li:my-0 prose-headings:text-white prose-a:text-bunq-accent prose-strong:text-white prose-code:text-bunq-accent prose-code:bg-white/10 prose-code:px-1 prose-code:rounded prose-pre:bg-white/5 prose-pre:border prose-pre:border-white/10">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
      </div>

      {/* Trip Blueprint card — shown when facts were extracted */}
      {blueprint && <BlueprintCard facts={blueprint} />}
    </div>
  );
}

function BlueprintCard({ facts }: { facts: ExtractedFacts }) {
  return (
    <div className="glass-bubble-assistant rounded-xl border border-bunq-accent/40 p-4 space-y-3">
      <div className="font-bold text-white text-base">Trip Blueprint</div>

      <div className="grid grid-cols-2 gap-3 text-xs">
        {facts.destination && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Destination</div>
            <div className="text-white font-semibold flex items-center gap-1">
              <MapPin className="h-3 w-3" aria-hidden /> {facts.destination}
            </div>
          </div>
        )}
        {facts.start_date && facts.end_date && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Duration</div>
            <div className="text-white font-semibold flex items-center gap-1">
              <Calendar className="h-3 w-3" aria-hidden />{" "}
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
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Budget</div>
            <div className="text-bunq-green font-bold text-sm flex items-center gap-1">
              <CreditCard className="h-3 w-3" aria-hidden /> {facts.total_budget} {facts.currency ?? "EUR"}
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
        {facts.spending_style && (
          <div>
            <div className="text-white/40 uppercase tracking-wide mb-0.5">Style</div>
            <div className="text-white font-semibold capitalize">{facts.spending_style}</div>
          </div>
        )}
      </div>
    </div>
  );
}

function QueuedImageChip({ file, onRemove }: { file: File; onRemove: () => void }) {
  const [src, setSrc] = useState<string>("");
  useEffect(() => {
    const url = URL.createObjectURL(file);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <div
      className="relative w-14 h-14 rounded-lg border border-white/10 overflow-hidden bg-white/[0.04] group"
      title={file.name}
    >
      {src && (
        <img
          src={src}
          alt={file.name}
          className="w-full h-full object-cover"
        />
      )}
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Remove ${file.name}`}
        className="absolute top-0.5 right-0.5 w-4 h-4 rounded-full bg-black/70 border border-white/20 flex items-center justify-center text-white/80 hover:text-bunq-danger hover:border-bunq-danger/60 opacity-0 group-hover:opacity-100 transition-opacity"
      >
        <X className="h-2.5 w-2.5" aria-hidden />
      </button>
    </div>
  );
}

function QueuedFileChip({ file, onRemove }: { file: File; onRemove: () => void }) {
  const Icon = fileTypeIcon(file.name, { mime: file.type });
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.06] px-2 py-1.5 text-xs text-white/80 max-w-[240px]"
      title={file.name}
    >
      <Icon className="h-4 w-4 flex-shrink-0 text-white/70" aria-hidden />
      <span className="truncate">{file.name}</span>
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Remove ${file.name}`}
        className="ml-1 text-white/40 hover:text-bunq-danger transition-colors"
      >
        <X className="h-3 w-3" aria-hidden />
      </button>
    </span>
  );
}

function OptimisticAttachmentChip({ file }: { file: File }) {
  const [src, setSrc] = useState<string>("");
  const isImage = isImageFile(file);
  useEffect(() => {
    if (!isImage) return;
    const url = URL.createObjectURL(file);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [file, isImage]);

  if (isImage) {
    return (
      <div
        className="w-14 h-14 rounded-lg border border-white/10 overflow-hidden bg-white/[0.04]"
        title={file.name}
      >
        {src && <img src={src} alt={file.name} className="w-full h-full object-cover" />}
      </div>
    );
  }
  const Icon = fileTypeIcon(file.name, { mime: file.type });
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.06] px-2 py-1 text-[11px] text-white/80 max-w-[220px]"
      title={file.name}
    >
      <Icon className="h-3.5 w-3.5 flex-shrink-0 text-white/70" aria-hidden />
      <span className="truncate">{file.name}</span>
    </span>
  );
}
