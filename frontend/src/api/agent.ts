import { apiGet, apiPostForm } from "./client";
import type { AgentChatResponse, AgentMessage, Checklist } from "../types";

export function getMessages(tripId: number) {
  return apiGet<AgentMessage[]>(`/api/trips/${tripId}/agent/messages`);
}

export function getChecklist(tripId: number) {
  return apiGet<Checklist>(`/api/trips/${tripId}/agent/checklist`);
}

export function getSuggestions(tripId: number) {
  return apiGet<{ suggestions: string[] }>(`/api/trips/${tripId}/agent/suggestions`);
}

export function sendChat(tripId: number, message: string, files: File[] = []) {
  const form = new FormData();
  form.set("message", message);
  for (const file of files) {
    form.append("files", file);
  }
  return apiPostForm<AgentChatResponse>(`/api/trips/${tripId}/agent/chat`, form);
}
