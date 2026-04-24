import { DragEvent, useRef, useState } from "react";

interface Props {
  onFiles: (files: File[]) => void;
  disabled?: boolean;
}

export default function UploadDropzone({ onFiles, disabled }: Props) {
  const [hover, setHover] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handle = (files: FileList | null) => {
    if (!files) return;
    const arr = Array.from(files);
    if (arr.length) onFiles(arr);
  };

  const onDrop = (e: DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setHover(false);
    if (disabled) return;
    handle(e.dataTransfer.files);
  };

  return (
    <label
      htmlFor="agent-upload"
      onDragOver={(e) => {
        e.preventDefault();
        if (!disabled) setHover(true);
      }}
      onDragLeave={() => setHover(false)}
      onDrop={onDrop}
      className={`block cursor-pointer rounded-xl border-2 border-dashed px-4 py-3 text-xs text-center transition ${
        hover
          ? "border-bunq bg-bunq/5"
          : "border-bunq-soft text-bunq/60 hover:border-bunq/40"
      } ${disabled ? "opacity-50 pointer-events-none" : ""}`}
    >
      Drop a screenshot, invoice, or PDF — or click to browse.
      <input
        id="agent-upload"
        ref={inputRef}
        type="file"
        multiple
        className="hidden"
        onChange={(e) => handle(e.target.files)}
      />
    </label>
  );
}
