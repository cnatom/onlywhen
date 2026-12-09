// OnlyWhen Blind E2EE Relay — Cloudflare Worker + Durable Object (WebSocket Hibernation + HTTP fallback)
// Deploy in 1 command: `cd relay/cloudflare-worker && npx wrangler deploy`
// The relay NEVER sees plaintext; it only forwards opaque encrypted envelopes between peers.

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/room\/([a-zA-Z0-9_-]{8,64})\/(ws|send|poll)$/);
    if (!match) {
      return new Response(
        JSON.stringify({ ok: true, service: "onlywhen-relay", ws: true, protocol: 2 }),
        { headers: { "Content-Type": "application/json" } }
      );
    }
    const [, roomId, action] = match;
    const id = env.RELAY_ROOMS.idFromName(roomId);
    const stub = env.RELAY_ROOMS.get(id);
    const forwardUrl = new URL(request.url);
    forwardUrl.pathname = "/" + action;
    return stub.fetch(new Request(forwardUrl.toString(), request));
  },
};

export class RelayRoom {
  constructor(state) {
    this.state = state;
    // Monotonic ms-seeded sequence so DO hibernation restarts never regress below an active client's cursor.
    this.seq = Date.now() * 1000;
    this.items = [];
  }

  _nextSeq() {
    const floor = Date.now() * 1000;
    this.seq = Math.max(this.seq + 1, floor);
    return this.seq;
  }

  _prune() {
    const cutoff = Date.now() - 120_000;
    this.items = this.items.filter((x) => x.ts >= cutoff).slice(-200);
  }

  _peerCounts() {
    const brain = this.state.getWebSockets("brain").length;
    const companion = this.state.getWebSockets("companion").length;
    return { brain, companion };
  }

  _broadcastPeerState() {
    const frame = JSON.stringify({ type: "peer_state", peers: this._peerCounts(), ts: Date.now() });
    for (const ws of this.state.getWebSockets()) {
      try {
        ws.send(frame);
      } catch {}
    }
  }

  _deliverEnvelope(channel, envelope, senderWs = null) {
    this._prune();
    const id = this._nextSeq();
    const item = { id, channel: String(channel || "default"), envelope, ts: Date.now() };
    this.items.push(item);

    // Channel "events" targets brain; channel "pet" targets companion.
    const targetTag = item.channel === "events" ? "brain" : item.channel === "pet" ? "companion" : null;
    const targets = targetTag ? this.state.getWebSockets(targetTag) : this.state.getWebSockets();
    const frame = JSON.stringify({ type: "envelope", id: item.id, channel: item.channel, envelope: item.envelope });
    let delivered = 0;
    for (const ws of targets) {
      if (ws === senderWs) continue;
      try {
        ws.send(frame);
        delivered += 1;
      } catch {}
    }
    return { id, delivered };
  }

  async fetch(request) {
    const url = new URL(request.url);

    // 1. Full-duplex WebSocket Hibernation endpoint (/ws?role=brain|companion)
    if (url.pathname === "/ws") {
      const upgrade = (request.headers.get("Upgrade") || "").toLowerCase();
      if (upgrade !== "websocket") {
        return new Response("Expected Upgrade: websocket", { status: 426 });
      }
      const rawRole = (url.searchParams.get("role") || "").toLowerCase();
      const role = rawRole === "brain" || rawRole === "companion" ? rawRole : "peer";
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      this.state.acceptWebSocket(server, [role]);

      // Notify both sides immediately so Brain can push a fresh snapshot on companion connect.
      try {
        server.send(JSON.stringify({ type: "welcome", role, peers: this._peerCounts(), ts: Date.now() }));
      } catch {}
      this._broadcastPeerState();

      return new Response(null, { status: 101, webSocket: client });
    }

    // 2. HTTP fallback / legacy send
    if (request.method === "POST" && url.pathname === "/send") {
      const body = await request.json();
      if (!body || !body.envelope) {
        return new Response(JSON.stringify({ ok: false, error: "envelope required" }), { status: 400 });
      }
      const { id, delivered } = this._deliverEnvelope(body.channel || "default", body.envelope);
      return new Response(JSON.stringify({ ok: true, id, delivered }), {
        headers: { "Content-Type": "application/json" },
      });
    }

    // 3. HTTP fallback / legacy poll (with cursor reset protection)
    if (request.method === "GET" && url.pathname === "/poll") {
      this._prune();
      const channel = url.searchParams.get("channel") || "default";
      let since = Number(url.searchParams.get("since") || "0");
      if (!Number.isFinite(since) || since < 0 || since > this.seq) {
        since = 0;
      }
      const matched = this.items.filter((x) => x.channel === channel && x.id > since);
      const cursor = matched.length ? matched[matched.length - 1].id : Math.min(since, this.seq);
      return new Response(JSON.stringify({ ok: true, cursor, items: matched, peers: this._peerCounts() }), {
        headers: { "Content-Type": "application/json" },
      });
    }

    return new Response("Not Found", { status: 404 });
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
    if (data.envelope) {
      this._deliverEnvelope(data.channel || "default", data.envelope, ws);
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
