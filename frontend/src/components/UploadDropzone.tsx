import { useRef } from "react";
import { Paperclip } from "lucide-react";

interface Props {
  onFiles: (files: File[]) => void;
  disabled?: boolean;
}

export default function UploadDropzone({ onFiles, disabled }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);

  const handle = (files: FileList | null) => {
    if (!files) return;
    const arr = Array.from(files);
    if (arr.length) onFiles(arr);
  };

  return (
    <>
      <button
        type="button"
        title="Attach screenshot, invoice, or PDF"
        aria-label="Attach file"
        onClick={() => inputRef.current?.click()}
        disabled={disabled}
        className="flex items-center justify-center w-10 h-10 rounded-xl border bg-white/[0.06] border-white/10 text-white/70 backdrop-blur-sm transition-colors hover:text-white hover:border-white/25 hover:bg-white/[0.1] disabled:opacity-50 disabled:cursor-not-allowed"
      >
        <Paperclip className="h-4 w-4" aria-hidden />
      </button>
      <input
        id="agent-upload"
        ref={inputRef}
        type="file"
        multiple
        className="hidden"
        accept="image/*,application/pdf,text/plain,text/csv,application/json,audio/*"
        onChange={(e) => {
          handle(e.target.files);
          e.target.value = "";
        }}
      />
    </>
  );
}
