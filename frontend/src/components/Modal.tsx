import { PropsWithChildren, useEffect } from "react";

interface Props {
  open: boolean;
  onClose: () => void;
  title?: string;
  /** When true the modal shrink-wraps its content instead of the default large panel. */
  compact?: boolean;
}

/**
 * Accessible-enough modal for a hackathon: ESC to close, backdrop click
 * to close, scroll-lock while open. No focus trap (kept intentionally
 * simple).
 */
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
        className="absolute inset-0 bg-bunq/40 backdrop-blur-sm"
        onClick={onClose}
      />
      <div
        className={`relative bg-white rounded-2xl shadow-2xl border border-bunq-soft w-full ${
          compact ? "max-w-md" : "max-w-2xl h-[85vh]"
        } flex flex-col overflow-hidden`}
        onClick={(e) => e.stopPropagation()}
      >
        {title !== undefined && (
          <div className="flex items-center justify-between px-5 py-3 border-b border-bunq-soft bg-bunq-warm/60">
            <h3 className="font-semibold">{title}</h3>
            <button
              onClick={onClose}
              className="text-bunq/60 hover:text-bunq text-xl leading-none"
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
