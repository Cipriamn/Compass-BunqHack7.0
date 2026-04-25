import { useEffect, useRef } from "react";

interface Props {
  /** Active MediaStream — when null, the canvas idles flat. */
  stream: MediaStream | null;
  /** Visible width × height in CSS pixels. Defaults are tuned for the
   *  inline recording indicator next to the mic button. */
  width?: number;
  height?: number;
  /** Number of bars across the canvas. */
  bars?: number;
  /** Optional accent override; defaults to a soft red matching the
   *  Recording… indicator. Pass a tailwind-resolved hex like "#ffffff"
   *  to switch the visualizer to the monochrome theme. */
  color?: string;
}

/**
 * Live audio waveform — reads frequency data from the Whisper recording
 * stream and renders animated bars. Uses Web Audio's AnalyserNode rather
 * than time-domain decoding; cheaper and visually punchier for a voice-
 * memo style indicator.
 */
export default function WaveformVisualizer({
  stream,
  width = 120,
  height = 28,
  bars = 24,
  color = "#FCA5A5", // tailwind red-300, matches the "Recording…" label
}: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.scale(dpr, dpr);

    let audioCtx: AudioContext | null = null;
    let analyser: AnalyserNode | null = null;
    let source: MediaStreamAudioSourceNode | null = null;
    let frameId = 0;
    // Backed by a concrete ArrayBuffer so getByteFrequencyData accepts it
    // under the strict Uint8Array<ArrayBuffer> typing.
    let dataArray: Uint8Array<ArrayBuffer> | null = null;

    if (stream) {
      const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      audioCtx = new Ctor();
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 64; // 32 frequency bins — plenty for a 24-bar viz
      analyser.smoothingTimeConstant = 0.6;
      source = audioCtx.createMediaStreamSource(stream);
      source.connect(analyser);
      dataArray = new Uint8Array(new ArrayBuffer(analyser.frequencyBinCount));
    }

    const gap = 2;
    const barWidth = Math.max(1, (width - gap * (bars - 1)) / bars);

    const draw = () => {
      ctx.clearRect(0, 0, width, height);

      if (analyser && dataArray) {
        analyser.getByteFrequencyData(dataArray);
        ctx.fillStyle = color;
        for (let i = 0; i < bars; i++) {
          // Sample across the lower 2/3 of the spectrum — speech sits there
          // and the high bins look noisy when otherwise empty.
          const binIdx = Math.floor((i / bars) * (dataArray.length * 0.66));
          const v = dataArray[binIdx] / 255; // 0..1
          const h = Math.max(2, v * height);
          const x = i * (barWidth + gap);
          const y = (height - h) / 2;
          ctx.fillRect(x, y, barWidth, h);
        }
      } else {
        // Idle: a centered flat line so the layout doesn't jump when the
        // stream attaches/detaches.
        ctx.fillStyle = "rgba(255,255,255,0.18)";
        for (let i = 0; i < bars; i++) {
          const x = i * (barWidth + gap);
          ctx.fillRect(x, height / 2 - 1, barWidth, 2);
        }
      }

      frameId = requestAnimationFrame(draw);
    };
    draw();

    return () => {
      cancelAnimationFrame(frameId);
      try {
        source?.disconnect();
      } catch {
        // disconnect is a no-op if already disconnected; swallow.
      }
      audioCtx?.close().catch(() => {});
    };
  }, [stream, width, height, bars, color]);

  return (
    <canvas
      ref={canvasRef}
      style={{ width, height, display: "block" }}
      aria-hidden
    />
  );
}
