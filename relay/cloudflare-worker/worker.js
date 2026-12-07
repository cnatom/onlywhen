// OnlyWhen Blind E2EE Relay — Cloudflare Worker + Durable Object (Free Tier)
// Deploy in 1 command: `cd relay/cloudflare-worker && npx wrangler deploy`
// The relay NEVER sees plaintext; it only holds encrypted envelopes in memory for 60s.

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/room\/([a-zA-Z0-9_-]{8,64})\/(send|poll)$/);
    if (!match) {
      return new Response(JSON.stringify({ ok: true, service: "onlywhen-relay" }), {
        headers: { "Content-Type": "application/json" },
      });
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
    this.seq = 0;
    this.items = [];
  }

  _prune() {
    const cutoff = Date.now() - 60_000;
    this.items = this.items.filter((x) => x.ts >= cutoff).slice(-120);
  }

  async fetch(request) {
    this._prune();
    const url = new URL(request.url);

    if (request.method === "POST" && url.pathname === "/send") {
      const body = await request.json();
      if (!body || !body.envelope) {
        return new Response(JSON.stringify({ ok: false, error: "envelope required" }), { status: 400 });
      }
      this.seq += 1;
      this.items.push({
        id: this.seq,
        channel: String(body.channel || "default"),
        envelope: body.envelope,
        ts: Date.now(),
      });
      return new Response(JSON.stringify({ ok: true, id: this.seq }), {
        headers: { "Content-Type": "application/json" },
      });
    }

    if (request.method === "GET" && url.pathname === "/poll") {
      const channel = url.searchParams.get("channel") || "default";
      const since = Number(url.searchParams.get("since") || "0");
      const matched = this.items.filter((x) => x.channel === channel && x.id > since);
      const cursor = matched.length ? matched[matched.length - 1].id : since;
      return new Response(JSON.stringify({ ok: true, cursor, items: matched }), {
        headers: { "Content-Type": "application/json" },
      });
    }

    return new Response("Not Found", { status: 404 });
  }
}
