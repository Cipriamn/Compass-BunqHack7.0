import {
  File,
  FileCode,
  FileImage,
  FileMusic,
  FileSpreadsheet,
  FileText,
  FileType,
  type LucideIcon,
} from "lucide-react";

export const IMAGE_EXTS = new Set(["png", "jpg", "jpeg", "gif", "webp", "heic", "bmp", "svg"]);
export const AUDIO_EXTS = new Set(["webm", "ogg", "mp3", "wav", "m4a", "aac", "flac", "opus"]);
export const PDF_EXTS = new Set(["pdf"]);
export const CSV_EXTS = new Set(["csv", "tsv"]);
export const JSON_EXTS = new Set(["json"]);
export const TEXT_EXTS = new Set(["txt", "md", "log", "rtf"]);

interface IconHint {
  mime?: string | null;
  /**
   * Server-side `kind` from multimodal_service: voice_note, flight,
   * hotel, receipt, itinerary, unknown, etc. We only special-case the
   * ones that imply a file family (voice_note → audio); the rest fall
   * through to extension-based detection.
   */
  kind?: string | null;
}

function ext(filename: string): string {
  return filename.split(".").pop()?.toLowerCase() ?? "";
}

export function isImageFile(file: File): boolean {
  if (file.type.startsWith("image/")) return true;
  return IMAGE_EXTS.has(ext(file.name));
}

export function isAudioFile(file: File): boolean {
  if (file.type.startsWith("audio/")) return true;
  return AUDIO_EXTS.has(ext(file.name));
}

/**
 * Pick the right lucide icon for a file based on its name and any
 * available hints (mime type from a `File` blob, or the server's
 * extracted `kind` after upload). Extension wins over mime so a
 * mistyped octet-stream still gets the right icon.
 */
export function fileTypeIcon(filename: string, hint: IconHint = {}): LucideIcon {
  const e = ext(filename);
  const mime = (hint.mime ?? "").toLowerCase();
  const kind = (hint.kind ?? "").toLowerCase();

  if (
    kind === "voice_note" ||
    kind === "voice" ||
    kind === "audio" ||
    mime.startsWith("audio/") ||
    AUDIO_EXTS.has(e)
  ) {
    return FileMusic;
  }
  if (kind === "image" || mime.startsWith("image/") || IMAGE_EXTS.has(e)) {
    return FileImage;
  }
  if (PDF_EXTS.has(e) || mime === "application/pdf") {
    return FileType;
  }
  if (CSV_EXTS.has(e) || mime === "text/csv" || mime === "text/tab-separated-values") {
    return FileSpreadsheet;
  }
  if (JSON_EXTS.has(e) || mime === "application/json") {
    return FileCode;
  }
  if (TEXT_EXTS.has(e) || mime.startsWith("text/")) {
    return FileText;
  }
  return File;
}
