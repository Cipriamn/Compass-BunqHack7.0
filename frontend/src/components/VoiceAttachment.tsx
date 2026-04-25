import { useEffect, useMemo, useRef, useState } from "react";
import { Pause, Play, X } from "lucide-react";

interface Props {
  file: File;
  onRemove: () => void;
}

const BARS = 32;

export default function VoiceAttachment({ file, onRemove }: Props) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [peaks, setPeaks] = useState<number[] | null>(null);
  const [duration, setDuration] = useState<number | null>(null);
  const [progress, setProgress] = useState(0);
  const [playing, setPlaying] = useState(false);

  const url = useMemo(() => URL.createObjectURL(file), [file]);
  useEffect(() => () => URL.revokeObjectURL(url), [url]);

  // Decode the recording once to extract amplitude peaks for a static waveform.
  useEffect(() => {
    let cancelled = false;
    const Ctor =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext })
        .webkitAudioContext;
    if (!Ctor) return;
    const ctx = new Ctor();
    file
      .arrayBuffer()
      .then((buf) => ctx.decodeAudioData(buf.slice(0)))
      .then((audio) => {
        if (cancelled) return;
        const channel = audio.getChannelData(0);
        const block = Math.floor(channel.length / BARS);
        const out: number[] = [];
        let max = 0;
        for (let i = 0; i < BARS; i++) {
          let sum = 0;
          const start = i * block;
          const end = Math.min(channel.length, start + block);
          for (let j = start; j < end; j++) sum += channel[j] * channel[j];
          const rms = Math.sqrt(sum / Math.max(1, end - start));
          out.push(rms);
          if (rms > max) max = rms;
        }
        setPeaks(out.map((v) => (max > 0 ? v / max : 0)));
        setDuration(audio.duration);
      })
      .catch(() => {
        if (!cancelled) setPeaks([]);
      })
      .finally(() => {
        ctx.close().catch(() => {});
      });
    return () => {
      cancelled = true;
    };
  }, [file]);

  const toggle = () => {
    const a = audioRef.current;
    if (!a) return;
    if (a.paused) {
      // If we're at the end (or close enough), rewind so play() actually
      // restarts the clip instead of being a no-op in some browsers.
      if (a.ended || (a.duration && a.currentTime >= a.duration - 0.05)) {
        a.currentTime = 0;
        setProgress(0);
      }
      a.play().catch(() => {});
    } else {
      a.pause();
    }
  };

  const handleTimeUpdate = () => {
    const a = audioRef.current;
    if (!a || !a.duration) return;
    setProgress(a.currentTime / a.duration);
  };

  const fmt = (s: number | null) => {
    if (s == null || !isFinite(s)) return "0:00";
    const m = Math.floor(s / 60);
    const sec = Math.floor(s % 60);
    return `${m}:${sec.toString().padStart(2, "0")}`;
  };

  const displayPeaks = peaks ?? Array.from({ length: BARS }, () => 0);

  return (
    <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.04] px-3 py-2 backdrop-blur-sm">
      <button
        type="button"
        onClick={toggle}
        aria-label={playing ? "Pause voice message" : "Play voice message"}
        className="flex items-center justify-center w-8 h-8 rounded-full bg-white/10 text-white/80 hover:bg-white/15 hover:text-white transition flex-shrink-0"
      >
        {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5 translate-x-[1px]" />}
      </button>

      <div
        className="flex items-center gap-[2px] h-6 flex-1 min-w-0"
        aria-hidden
      >
        {displayPeaks.map((v, i) => {
          const played = i / BARS <= progress;
          const h = Math.max(2, v * 24);
          return (
            <span
              key={i}
              className="flex-1 rounded-full transition-colors"
              style={{
                height: `${h}px`,
                backgroundColor: played
                  ? "rgba(255,255,255,0.85)"
                  : "rgba(255,255,255,0.28)",
              }}
            />
          );
        })}
      </div>

      <span className="text-[10px] tabular-nums text-white/50 flex-shrink-0">
        {fmt(duration)}
      </span>

      <button
        type="button"
        onClick={onRemove}
        aria-label="Remove voice message"
        className="text-white/40 hover:text-bunq-danger transition flex-shrink-0"
      >
        <X className="h-3.5 w-3.5" />
      </button>

      <audio
        ref={audioRef}
        src={url}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false);
          setProgress(0);
        }}
        onTimeUpdate={handleTimeUpdate}
        onLoadedMetadata={(e) => {
          const d = (e.currentTarget as HTMLAudioElement).duration;
          if (isFinite(d)) setDuration(d);
        }}
      />
    </div>
  );
}
