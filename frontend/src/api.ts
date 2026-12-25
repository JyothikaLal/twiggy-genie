import type { StreamEvent, TurnResult } from "./types";
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); this.name = "ApiError"; }
}
async function errorFrom(response: Response): Promise<ApiError> {
  let message = response.status === 503 ? "The backend is unavailable. Check that Uvicorn and PostgreSQL are running." : `Request failed (${response.status}).`;
  try {
    const { detail } = await response.json();
    if (typeof detail === "string") message = detail;
    else if (Array.isArray(detail)) message = detail.map(d => `${d.loc?.slice(1).join(".") || "Input"}: ${d.msg}`).join("; ");
    else if (typeof detail?.message === "string") message = detail.message;
  } catch { /* Never render HTML proxy errors or raw responses. */ }
  return new ApiError(response.status, message);
}
export async function api<T>(path: string, token?: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body) headers.set("Content-Type", "application/json");
  const response = await fetch(`/api${path}`, { ...options, headers, cache: "no-store" });
  if (!response.ok) throw await errorFrom(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}
export const post = (body?: unknown): RequestInit => ({ method: "POST", ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

// SSE frames may be split at arbitrary UTF-8 bytes, CRLF boundaries, or JSON
// fields. Decode incrementally and parse only complete blank-line-delimited frames.
export class SSEParser {
  private buffer = "";
  push(chunk: string): StreamEvent[] {
    this.buffer += chunk;
    const events: StreamEvent[] = [];
    for (;;) {
      const separator = /\r?\n\r?\n/.exec(this.buffer);
      if (!separator) break;
      const frame = this.buffer.slice(0, separator.index);
      this.buffer = this.buffer.slice(separator.index + separator[0].length);
      const data = frame.split(/\r?\n/).filter(line => line.startsWith("data:")).map(line => line.slice(5).replace(/^ /, "")).join("\n");
      if (data) events.push(JSON.parse(data) as StreamEvent);
    }
    if (this.buffer.length > 2_000_000) throw new Error("Chat event exceeded the supported size.");
    return events;
  }
  finish() {
    if (this.buffer.trim()) throw new Error("The chat stream ended with an incomplete event.");
  }
}
export async function streamChat(token: string, sessionId: string, message: string, onEvent: (event: StreamEvent) => void, signal?: AbortSignal): Promise<TurnResult> {
  const response = await fetch(`/api/chat/sessions/${encodeURIComponent(sessionId)}/stream`, {
    method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ message }), signal, cache: "no-store"
  });
  if (!response.ok) throw await errorFrom(response);
  if (!response.body || !response.headers.get("content-type")?.includes("text/event-stream")) throw new Error("The backend did not return a chat stream.");
  const reader = response.body.getReader(), decoder = new TextDecoder(), parser = new SSEParser();
  let final: TurnResult | undefined;
  function consume(events: StreamEvent[]) {
    for (const event of events) {
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "done") final = event.result;
      onEvent(event);
    }
  }
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      consume(parser.push(decoder.decode(value, { stream: true })));
    }
    consume(parser.push(decoder.decode()));
    parser.finish();
    if (!final) throw new Error("Chat interrupted. Check your cart and orders before trying again.");
    return final;
  } finally { await reader.cancel().catch(() => {}); reader.releaseLock(); }
}
