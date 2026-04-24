/**
 * Thin fetch wrapper.
 *
 * Vite dev server proxies `/api` → backend at http://localhost:8000.
 * In production a reverse proxy should do the same, so relative URLs
 * work in both environments.
 */

const BASE = import.meta.env.VITE_API_BASE ?? "";

export class ApiError extends Error {
  constructor(
    public status: number,
    public payload: unknown,
  ) {
    super(`API ${status}`);
  }
}

async function parse<T>(response: Response): Promise<T> {
  const contentType = response.headers.get("content-type") ?? "";
  const body = contentType.includes("application/json")
    ? await response.json()
    : await response.text();
  if (!response.ok) {
    throw new ApiError(response.status, body);
  }
  return body as T;
}

export async function apiGet<T>(path: string): Promise<T> {
  return parse<T>(await fetch(`${BASE}${path}`, { method: "GET" }));
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return parse<T>(
    await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    }),
  );
}

export async function apiPatch<T>(path: string, body?: unknown): Promise<T> {
  return parse<T>(
    await fetch(`${BASE}${path}`, {
      method: "PATCH",
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    }),
  );
}

export async function apiDelete(path: string): Promise<void> {
  const response = await fetch(`${BASE}${path}`, { method: "DELETE" });
  if (!response.ok) throw new ApiError(response.status, await response.text());
}

export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  return parse<T>(
    await fetch(`${BASE}${path}`, {
      method: "POST",
      body: form,
    }),
  );
}
