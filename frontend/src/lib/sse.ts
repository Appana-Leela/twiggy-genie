import { API_BASE_URL, getApiAccessToken } from "@/lib/api";

export interface SSEEventPayload {
  event: string;
  data: Record<string, unknown>;
}

/**
 * Parse raw SSE text blocks (separated by blank line) into typed events.
 * Exported separately so it can be unit-tested cleanly.
 */
export function parseSSEChunk(buffer: string): {
  events: SSEEventPayload[];
  remainder: string;
} {
  const parts = buffer.split("\n\n");
  const remainder = parts.pop() ?? "";
  const events: SSEEventPayload[] = [];

  for (const block of parts) {
    let eventName = "";
    let dataLine = "";
    for (const rawLine of block.split("\n")) {
      const line = rawLine.trimEnd();
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLine += line.slice(5).trim();
      }
    }
    if (eventName && dataLine) {
      try {
        events.push({ event: eventName, data: JSON.parse(dataLine) as Record<string, unknown> });
      } catch {
        events.push({ event: "error", data: { code: "SSE_PARSE_ERROR", message: "Malformed SSE payload" } });
      }
    }
  }
  return { events, remainder };
}

export async function streamGenieChat(params: {
  message: string;
  conversationId?: string | null;
  onEvent: (ev: SSEEventPayload) => void;
  signal?: AbortSignal;
}): Promise<void> {
  const token = getApiAccessToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE_URL}/api/genie/chat`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      message: params.message,
      conversation_id: params.conversationId ?? null,
    }),
    signal: params.signal,
  });

  if (!response.ok || !response.body) {
    let detail = `Request failed (${response.status})`;
    try {
      const json = (await response.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      // keep default detail
    }
    throw new Error(detail);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSSEChunk(buffer);
    buffer = parsed.remainder;
    for (const ev of parsed.events) {
      params.onEvent(ev);
    }
  }
  if (buffer.trim()) {
    const tail = parseSSEChunk(`${buffer}\n\n`);
    for (const ev of tail.events) {
      params.onEvent(ev);
    }
  }
}
