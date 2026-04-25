import { PropsWithChildren, useEffect } from "react";

interface Props {
  open: boolean;
  onClose: () => void;
  title?: string;
  compact?: boolean;
}

export default function Modal({
  open,
  onClose,
  title,
  compact,
  children,
}: PropsWithChildren<Props>) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        className="absolute inset-0 bg-black/70 backdrop-blur-sm"
        onClick={onClose}
      />
      <div
        className={`relative bg-bunq-soft rounded-2xl border border-white/[0.08] shadow-2xl w-full ${
          compact ? "max-w-md" : "max-w-2xl h-[85vh]"
        } flex flex-col overflow-hidden`}
        onClick={(e) => e.stopPropagation()}
      >
        {title !== undefined && (
          <div className="flex items-center justify-between px-5 py-3 border-b border-white/[0.08]">
            <h3 className="font-semibold text-white">{title}</h3>
            <button
              onClick={onClose}
              className="text-white/40 hover:text-white text-xl leading-none"
              aria-label="Close"
            >
              ×
            </button>
          </div>
        )}
        <div className="flex-1 min-h-0 overflow-hidden">{children}</div>
      </div>
    </div>
  );
}
