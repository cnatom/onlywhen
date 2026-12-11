// OnlyWhen Blind E2EE Relay — Pure WebSocket Hibernation (Cloudflare Durable Object)
// Deploy in 1 command: `cd relay/cloudflare-worker && npx wrangler deploy`
// Zero persistence, zero plaintext inspection, pure real-time WebSocket forwarding.

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/room\/([a-zA-Z0-9_-]{8,64})\/ws$/);
    if (!match) {
      return new Response(
        JSON.stringify({ ok: true, service: "onlywhen-relay", ws: true, protocol: 2 }),
        { headers: { "Content-Type": "application/json" } }
      );
    }
    const [, roomId] = match;
    const id = env.RELAY_ROOMS.idFromName(roomId);
    const stub = env.RELAY_ROOMS.get(id);
    const forwardUrl = new URL(request.url);
    forwardUrl.pathname = "/ws";
    return stub.fetch(new Request(forwardUrl.toString(), request));
  },
};

export class RelayRoom {
  constructor(state) {
    this.state = state;
  }

  _peerCounts() {
    return {
      brain: this.state.getWebSockets("brain").length,
      companion: this.state.getWebSockets("companion").length,
    };
  }

  _broadcastPeerState() {
    const frame = JSON.stringify({ type: "peer_state", peers: this._peerCounts(), ts: Date.now() });
    for (const ws of this.state.getWebSockets()) {
      try {
        ws.send(frame);
      } catch {}
    }
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname !== "/ws") {
      return new Response("Not Found", { status: 404 });
    }
    const upgrade = (request.headers.get("Upgrade") || "").toLowerCase();
    if (upgrade !== "websocket") {
      return new Response("Expected Upgrade: websocket", { status: 426 });
    }
    const rawRole = (url.searchParams.get("role") || "").toLowerCase();
    const role = rawRole === "brain" || rawRole === "companion" ? rawRole : "peer";
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    this.state.acceptWebSocket(server, [role]);

    try {
      server.send(JSON.stringify({ type: "welcome", role, peers: this._peerCounts(), ts: Date.now() }));
    } catch {}
    this._broadcastPeerState();

    return new Response(null, { status: 101, webSocket: client });
  }

  async webSocketMessage(ws, message) {
    let data;
    try {
      const text = typeof message === "string" ? message : new TextDecoder().decode(message);
      data = JSON.parse(text);
    } catch {
      return;
    }
    if (!data || typeof data !== "object") return;
    if (data.type === "ping") {
      try {
        ws.send(JSON.stringify({ type: "pong", ts: Date.now(), peers: this._peerCounts() }));
      } catch {}
      return;
    }
    if (!data.envelope) return;

    const channel = String(data.channel || "default");
    const targetTag = channel === "events" ? "brain" : channel === "pet" ? "companion" : null;
    const targets = targetTag ? this.state.getWebSockets(targetTag) : this.state.getWebSockets();
    const frame = JSON.stringify({ type: "envelope", channel, envelope: data.envelope });
    for (const target of targets) {
      if (target === ws) continue;
      try {
        target.send(frame);
      } catch {}
    }
  }

  async webSocketClose(ws) {
    try {
      ws.close();
    } catch {}
    this._broadcastPeerState();
  }

  async webSocketError(ws) {
    try {
      ws.close();
    } catch {}
    this._broadcastPeerState();
  }
}
