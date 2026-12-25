import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
  ShoppingCart,
} from "lucide-react";
import { fetchCart, extractApiError } from "@/lib/api";
import { streamGenieChat, type SSEEventPayload } from "@/lib/sse";
import type { Order, OrderPreview } from "@/types/api";
import { PricingSummary } from "@/components/PricingSummary";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/alert";

interface ChatEntry {
  id: string;
  role: "user" | "assistant";
  text: string;
}

interface TraceEntry {
  call_id: string;
  name: string;
  arguments: Record<string, unknown>;
  is_error?: boolean;
  error_code?: string | null;
  untrusted_content_warning?: boolean;
}

export function GenieChatPage() {
  const qc = useQueryClient();
  const [messages, setMessages] = useState<ChatEntry[]>([]);
  const [traces, setTraces] = useState<TraceEntry[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [lastOrder, setLastOrder] = useState<Order | null>(null);
  const [usage, setUsage] = useState<{ total_tokens?: number; latency_ms?: number; tool_call_count?: number } | null>(
    null
  );
  const abortRef = useRef<AbortController | null>(null);

  const cartQuery = useQuery({ queryKey: ["cart"], queryFn: fetchCart });

  const sendMessage = async (textToSend: string) => {
    const trimmed = textToSend.trim();
    if (!trimmed || streaming) return;
    setError(null);
    setInput("");
    setStreaming(true);

    const userEntry: ChatEntry = { id: `u-${Date.now()}`, role: "user", text: trimmed };
    const assistantId = `a-${Date.now()}`;
    setMessages((prev) => [...prev, userEntry, { id: assistantId, role: "assistant", text: "" }]);

    const controller = new AbortController();
    abortRef.current = controller;

    const handleEvent = (ev: SSEEventPayload) => {
      if (ev.event === "session") {
        setConversationId(String(ev.data.conversation_id ?? ""));
      } else if (ev.event === "token") {
        const chunk = String(ev.data.text ?? "");
        setMessages((prev) =>
          prev.map((m) => (m.id === assistantId ? { ...m, text: m.text + chunk } : m))
        );
      } else if (ev.event === "tool_call") {
        setTraces((prev) => [
          ...prev,
          {
            call_id: String(ev.data.call_id),
            name: String(ev.data.name),
            arguments: (ev.data.arguments as Record<string, unknown>) ?? {},
          },
        ]);
      } else if (ev.event === "tool_result") {
        const cid = String(ev.data.call_id);
        setTraces((prev) =>
          prev.map((t) =>
            t.call_id === cid
              ? {
                  ...t,
                  is_error: Boolean(ev.data.is_error),
                  error_code: (ev.data.error_code as string | null) ?? null,
                  untrusted_content_warning: Boolean(ev.data.untrusted_content_warning),
                }
              : t
          )
        );
      } else if (ev.event === "cart_updated") {
        qc.setQueryData(["cart"], ev.data);
      } else if (ev.event === "preview_ready") {
        setPreview(ev.data as unknown as OrderPreview);
        void qc.invalidateQueries({ queryKey: ["cart"] });
      } else if (ev.event === "order_updated") {
        setLastOrder(ev.data as unknown as Order);
        setPreview(null);
        void qc.invalidateQueries({ queryKey: ["cart"] });
        void qc.invalidateQueries({ queryKey: ["orders"] });
      } else if (ev.event === "error") {
        setError(String(ev.data.message ?? "Genie encountered an error."));
      } else if (ev.event === "done") {
        setUsage({
          total_tokens: Number(ev.data.total_tokens ?? 0),
          latency_ms: Number(ev.data.latency_ms ?? 0),
          tool_call_count: Number(ev.data.tool_call_count ?? 0),
        });
      }
    };

    try {
      await streamGenieChat({
        message: trimmed,
        conversationId,
        onEvent: handleEvent,
        signal: controller.signal,
      });
    } catch (err) {
      setError(extractApiError(err));
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  };

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void sendMessage(input);
  };

  const cart = cartQuery.data;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="flex items-center gap-2 text-3xl font-bold tracking-tight">
            <Sparkles className="h-7 w-7 text-primary" aria-hidden="true" />
            Genie AI Ordering
          </h1>
          <p className="text-sm text-muted-foreground">
            Describe what you want naturally. Genie checks safety constraints, shows a preview, and
            waits for your explicit YES before placing any order.
          </p>
        </div>
        {usage && (
          <div className="flex gap-2 text-xs">
            <Badge variant="outline">Tools: {usage.tool_call_count}</Badge>
            <Badge variant="outline">Tokens: {usage.total_tokens}</Badge>
            <Badge variant="outline">{usage.latency_ms} ms</Badge>
          </div>
        )}
      </div>

      {error && <Alert variant="destructive">{error}</Alert>}

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Chat Column */}
        <Card className="flex min-h-[540px] flex-col lg:col-span-2">
          <CardHeader className="border-b pb-3">
            <CardTitle className="text-base">Conversation</CardTitle>
            <CardDescription>
              Try: &ldquo;Order something spicy under ₹300 in Bengaluru, no peanuts, I&apos;m veg&rdquo;
            </CardDescription>
          </CardHeader>

          <CardContent className="flex flex-1 flex-col gap-4 p-4">
            <div
              className="flex-1 space-y-3 overflow-y-auto rounded-md bg-muted/20 p-3"
              aria-live="polite"
              aria-label="Chat messages"
            >
              {messages.length === 0 ? (
                <p className="py-12 text-center text-sm text-muted-foreground">
                  Start a conversation with Twiggy Genie below.
                </p>
              ) : (
                messages.map((m) => (
                  <div
                    key={m.id}
                    className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
                  >
                    <div
                      className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm ${
                        m.role === "user"
                          ? "bg-primary text-primary-foreground"
                          : "border bg-background text-foreground"
                      }`}
                    >
                      {m.text || (streaming ? "Thinking..." : "")}
                    </div>
                  </div>
                ))
              )}

              {preview && (
                <Alert variant="warning" className="space-y-3">
                  <p className="font-semibold">Order Preview Ready — {preview.restaurant_name}</p>
                  <PricingSummary pricing={preview.pricing} />
                  {preview.requires_high_value_confirm ? (
                    <Link to={`/confirm-high-value/${preview.confirmation_record_id}`}>
                      <Button type="button" size="sm" variant="outline">
                        <ShieldCheck className="mr-1.5 h-4 w-4" aria-hidden="true" />
                        Approve Order Above ₹2,000
                      </Button>
                    </Link>
                  ) : (
                    <Button
                      type="button"
                      size="sm"
                      disabled={streaming}
                      onClick={() => void sendMessage("Yes, confirm and place the order.")}
                    >
                      Yes, Place Order (₹{preview.pricing.total})
                    </Button>
                  )}
                </Alert>
              )}

              {lastOrder && (
                <Alert variant="success" className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    Order <strong>{lastOrder.order_number}</strong> placed ({lastOrder.status}).
                  </span>
                  <Link to={`/orders/${lastOrder.id}/track`}>
                    <Button type="button" size="sm" variant="outline">
                      Track Order
                    </Button>
                  </Link>
                </Alert>
              )}
            </div>

            <form onSubmit={handleSubmit} className="flex gap-2">
              <label htmlFor="genie-input" className="sr-only">
                Message Twiggy Genie
              </label>
              <input
                id="genie-input"
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void sendMessage(input);
                  }
                }}
                placeholder="Ask Genie to find dishes, edit your cart, or track orders..."
                className="flex min-h-[48px] flex-1 rounded-md border border-input bg-background px-3 text-base focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
              <Button type="submit" className="min-h-[48px]" disabled={streaming || !input.trim()}>
                <Send className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {streaming ? "Sending..." : "Send"}
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Live Cart + Tool Trace Column */}
        <div className="space-y-4">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <ShoppingCart className="h-4 w-4 text-primary" aria-hidden="true" />
                Live Cart
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {!cart || cart.items.length === 0 ? (
                <p className="text-muted-foreground">Cart is empty.</p>
              ) : (
                <>
                  <p className="font-medium">{cart.restaurant_name}</p>
                  <ul className="space-y-1 text-xs">
                    {cart.items.map((it) => (
                      <li key={it.dish_id} className="flex justify-between">
                        <span>
                          {it.quantity}× {it.name}
                        </span>
                        <span>₹{it.line_total}</span>
                      </li>
                    ))}
                  </ul>
                  <PricingSummary pricing={cart.pricing} />
                  <Link to="/checkout" className="block">
                    <Button type="button" size="sm" variant="outline" className="w-full">
                      Open Checkout
                    </Button>
                  </Link>
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <Wrench className="h-4 w-4 text-primary" aria-hidden="true" />
                Live Tool-Call Trace
              </CardTitle>
              <CardDescription>Real backend tool executions</CardDescription>
            </CardHeader>
            <CardContent className="max-h-72 space-y-2 overflow-y-auto text-xs">
              {traces.length === 0 ? (
                <p className="text-muted-foreground">No tool calls yet.</p>
              ) : (
                traces.map((t) => (
                  <div key={t.call_id} className="rounded-md border p-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold">{t.name}</span>
                      <div className="flex gap-1">
                        {t.untrusted_content_warning && (
                          <Badge variant="warning" className="gap-1 px-1.5 py-0">
                            <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                            Injected Data Flagged
                          </Badge>
                        )}
                        {t.is_error === true && (
                          <Badge variant="destructive" className="px-1.5 py-0">
                            {t.error_code || "Error"}
                          </Badge>
                        )}
                        {t.is_error === false && (
                          <Badge variant="success" className="px-1.5 py-0">
                            OK
                          </Badge>
                        )}
                      </div>
                    </div>
                    <pre className="mt-1 overflow-x-auto text-[11px] text-muted-foreground">
                      {JSON.stringify(t.arguments)}
                    </pre>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
