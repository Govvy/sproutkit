import type { LiveProvider } from "@refinedev/core";

import { tokenStore } from "../utils/storage";
import { applyMessageCreated, applyNotificationCreated, refetchLiveData } from "./liveCache";
import { dispatch, liveChannels } from "./liveDispatch";

// Same-origin WebSocket: in dev the vite proxy forwards /api/v1/ws to the
// backend (works through outer proxies and locally); in production nginx does
// the same. Override with VITE_WS_URL when a direct endpoint is preferred.
const wsProtocol = window.location.protocol === "https:" ? "wss" : "ws";
const WS_URL =
  import.meta.env.VITE_WS_URL || `${wsProtocol}://${window.location.host}/api/v1/ws`;

// Heartbeat keeps intermediaries (nginx default: 60s idle) from dropping the
// connection; intervals stay well below that in both directions (client ping,
// server pong).
const PING_INTERVAL_MS = 25_000;
// Backoff schedule for reconnects with jitter, so a deployment blip doesn't
// turn every client into a synchronized reconnect storm.
const RECONNECT_DELAYS_MS = [1_000, 2_000, 5_000, 10_000];

type Callback = (params: { type: string; payload: { ids?: string[]; data?: unknown } }) => void;

export type LiveEventHandler = Callback;

export { liveChannels };

const callbacks = new Map<string, Set<Callback>>();
let ws: WebSocket | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let pingTimer: ReturnType<typeof setInterval> | null = null;
let reconnectAttempt = 0;
// Set when a socket that was receiving events goes away.
let missedEvents = false;
let receiving = false;

function markDropped(): void {
  if (receiving) missedEvents = true;
  receiving = false;
}

function stopPing(): void {
  if (pingTimer) clearInterval(pingTimer);
  pingTimer = null;
}

function send(frame: Record<string, unknown>): void {
  if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(frame));
}

function scheduleReconnect(): void {
  if (reconnectTimer) return;
  const base = RECONNECT_DELAYS_MS[Math.min(reconnectAttempt, RECONNECT_DELAYS_MS.length - 1)];
  const delay = base + Math.random() * base;
  reconnectAttempt += 1;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, delay);
}

function closeSocket(): void {
  stopPing();
  markDropped();
  if (!ws) return;
  ws.onclose = null;
  ws.onerror = null;
  ws.onmessage = null;
  ws.close();
  ws = null;
}

function connect(): void {
  const access = tokenStore.getAccess();
  if (!access) return;
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) return;
  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    reconnectAttempt = 0;
    console.info("[live] websocket connected");
    // First-message auth: the token never travels in the URL (proxy/access
    // logs). The server replies `{"event": "connected"}` once registered.
    send({ type: "auth", token: access });
    stopPing();
    pingTimer = setInterval(() => send({ type: "ping" }), PING_INTERVAL_MS);
  };

  ws.onmessage = (event) => {
    let message: { event?: string; data?: unknown };
    try {
      message = JSON.parse(event.data as string);
    } catch {
      return;
    }
    if (message?.event === "connected") {
      // From here on events arrive again, so a refetch now leaves no gap.
      receiving = true;
      if (missedEvents) refetchLiveData();
      missedEvents = false;
      return;
    }
    if (!message?.event || message.event === "pong") return;
    receive(message.event, message.data);
  };

  ws.onclose = (event) => {
    stopPing();
    markDropped();
    console.warn(`[live] websocket closed (code=${event.code}) — reconnecting`);
    scheduleReconnect();
  };
  ws.onerror = () => ws?.close();
}

function emit(channel: string, type: string, data: unknown): void {
  const listeners = callbacks.get(channel);
  listeners?.forEach((callback) => callback({ type, payload: { data } }));
}

function receive(event: string, data: unknown): void {
  if (event === "notification.created") applyNotificationCreated(data);
  else if (event === "message.created") applyMessageCreated(data);
  dispatch(event, data, emit);
}

// Reconnect with the fresh token on login/refresh; drop the socket on logout.
tokenStore.onTokensChanged(() => {
  closeSocket();
  if (tokenStore.getAccess()) connect();
});

/**
 * Typed subscription for app code: registers a handler and (re)opens the
 * socket if needed. Returns the unsubscribe function, so effects can simply
 * `return subscribeLive(...)`.
 */
export function subscribeLive(channel: string, handler: LiveEventHandler): () => void {
  if (!callbacks.has(channel)) callbacks.set(channel, new Set());
  callbacks.get(channel)!.add(handler);
  connect();
  return () => {
    callbacks.get(channel)?.delete(handler);
  };
}

export const liveProvider: LiveProvider = {
  subscribe: ({ channel, callback }) => {
    if (!callbacks.has(channel)) callbacks.set(channel, new Set());
    callbacks.get(channel)!.add(callback as Callback);
    connect();
    return Promise.resolve();
  },

  unsubscribe: ({ channel, callback }) => {
    callbacks.get(channel)?.delete(callback as Callback);
    return Promise.resolve();
  },

  publish: async () => {
    return;
  },
};
