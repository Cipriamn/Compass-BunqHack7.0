import { apiPostForm } from "./client";

export interface UploadRecord {
  id: number;
  trip_id: number | null;
  filename: string;
  mime_type: string | null;
  size_bytes: number;
  uploaded_at: string;
}

export function uploadFile(file: File, tripId?: number) {
  const form = new FormData();
  form.set("file", file);
  if (tripId != null) form.set("trip_id", String(tripId));
  return apiPostForm<UploadRecord>("/api/uploads", form);
}
