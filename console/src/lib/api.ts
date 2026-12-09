// Thin typed client for the Relay API (/api → relay-api via nginx in Docker, via Vite's proxy in dev).
// The key lives in localStorage for this local console; production would sit behind SSO.

export type Session = { apiKey: string; tenantId?: string };

const KEY = "relay.session";

export function getSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

export function setSession(s: Session | null) {
  try {
    if (s) localStorage.setItem(KEY, JSON.stringify(s));
    else localStorage.removeItem(KEY);
  } catch {
    /* private mode: session lasts for the tab only */
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}, key = getSession()?.apiKey): Promise<T> {
  const headers = new Headers(init.headers);
  if (key) headers.set("Authorization", `Bearer ${key}`);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const res = await fetch(`/api${path}`, { ...init, headers });
  if (!res.ok) {
    let body: any = undefined;
    try { body = await res.json(); } catch { /* not json */ }
    const msg = body?.detail ?? body?.title ?? res.statusText;
    if (res.status === 401) window.dispatchEvent(new Event("relay:unauthorized"));
    throw new ApiError(res.status, typeof msg === "string" ? msg : JSON.stringify(msg), body);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  post: <T,>(path: string, body?: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) }),
  raw: request,
};

/** Server-Sent Events over fetch (EventSource can't send an Authorization header). */
export async function streamSSE(path: string, onEvent: (event: string, data: any) => void, signal?: AbortSignal): Promise<void> {
  const res = await fetch(`/api${path}`, {
    signal, headers: { Authorization: `Bearer ${getSession()?.apiKey ?? ""}`, Accept: "text/event-stream" },
  });
  if (!res.ok || !res.body) throw new ApiError(res.status, res.statusText);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.search(/\r?\n\r?\n/)) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx).replace(/^\r?\n\r?\n/, "");
      let event = "message";
      const data: string[] = [];
      for (const line of block.split(/\r?\n/)) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      const joined = data.join("\n");
      try { onEvent(event, JSON.parse(joined)); } catch { onEvent(event, joined); }
    }
  }
}

// ------------------------------------------------------------------ types (subset of the API)
export type Run = {
  id: string; agent: string; status: string; tainted: boolean; trigger: Record<string, any>;
  budget: Record<string, number>; spent: Record<string, any>; outcome: Record<string, any>; error?: string | null;
  parent_run_id?: string | null; started_at?: string | null; finished_at?: string | null;
};
export type Approval = {
  id: string; run_id: string; kind: string; status: string; request: Record<string, any>; channel: string;
  decided_by?: string | null; reason?: string | null; created_at?: string | null; decided_at?: string | null;
  agent?: string; trigger?: Record<string, any>; run_tainted?: boolean;
};
export type RunEvent = { seq: number; type: string; payload: Record<string, any>; tokens?: number; cost_usd?: number; ts?: string };
export type Outbox = { id: string; run_id?: string | null; integration: string; action: string; target: string; payload: Record<string, any>; dry_run: boolean; created_at?: string | null };
