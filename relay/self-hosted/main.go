// OnlyWhen Blind E2EE Relay — Lightweight Go WebSocket + HTTP fallback server.
// Protocol-compatible with relay/cloudflare-worker/worker.js:
//   - GET  /health
//   - GET  /room/{roomId}/ws?role=brain|companion   (full-duplex WebSocket)
//   - POST /room/{roomId}/send                      (HTTP fallback)
//   - GET  /room/{roomId}/poll?channel=...&since=.. (HTTP fallback)
//
// Zero disk persistence, zero plaintext inspection, per-room connection & rate limits.
package main

import (
	"encoding/json"
	"flag"
	"log"
	"net/http"
	"regexp"
	"strconv"
	"sync"
	"sync/atomic"
	"time"

	"github.com/gorilla/websocket"
)

const (
	maxFrameBytes       = 2 * 1024 * 1024 // 2 MiB per frame (anti-abuse)
	maxBrainsPerRoom    = 2
	maxCompanionsPerRm  = 6
	maxBufferedItems    = 200
	itemTTL             = 120 * time.Second
	roomIdleTTL         = 10 * time.Minute
	writeTimeout        = 10 * time.Second
	readIdleTimeout     = 90 * time.Second
	maxBurstPerSec      = 60
)

var (
	roomPathRe = regexp.MustCompile(`^/room/([a-zA-Z0-9_-]{8,64})/(ws|send|poll)$`)
	upgrader   = websocket.Upgrader{
		ReadBufferSize:  4096,
		WriteBufferSize: 4096,
		CheckOrigin:     func(r *http.Request) bool { return true },
	}
)

type envelopeItem struct {
	ID       int64           `json:"id"`
	Channel  string          `json:"channel"`
	Envelope json.RawMessage `json:"envelope"`
	TS       int64           `json:"ts"`
}

type peerConn struct {
	ws   *websocket.Conn
	role string
	mu   sync.Mutex
}

func (p *peerConn) sendText(data []byte) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	_ = p.ws.SetWriteDeadline(time.Now().Add(writeTimeout))
	return p.ws.WriteMessage(websocket.TextMessage, data)
}

type room struct {
	id         string
	mu         sync.Mutex
	seq        int64
	items      []envelopeItem
	peers      map[*peerConn]struct{}
	lastActive time.Time
	winSec     int64
	winCount   int
}

func newRoom(id string) *room {
	now := time.Now()
	return &room{
		id:         id,
		seq:        now.UnixMilli() * 1000,
		peers:      make(map[*peerConn]struct{}),
		lastActive: now,
	}
}

func (r *room) allowRateLocked() bool {
	sec := time.Now().Unix()
	if sec != r.winSec {
		r.winSec = sec
		r.winCount = 0
	}
	r.winCount++
	return r.winCount <= maxBurstPerSec
}

func (r *room) nextSeqLocked() int64 {
	floor := time.Now().UnixMilli() * 1000
	if r.seq+1 > floor {
		r.seq++
	} else {
		r.seq = floor
	}
	return r.seq
}

func (r *room) pruneLocked() {
	cutoff := time.Now().Add(-itemTTL).UnixMilli()
	out := r.items[:0]
	for _, it := range r.items {
		if it.TS >= cutoff {
			out = append(out, it)
		}
	}
	if len(out) > maxBufferedItems {
		out = out[len(out)-maxBufferedItems:]
	}
	r.items = out
}

func (r *room) peerCountsLocked() map[string]int {
	brain, comp := 0, 0
	for p := range r.peers {
		switch p.role {
		case "brain":
			brain++
		case "companion":
			comp++
		}
	}
	return map[string]int{"brain": brain, "companion": comp}
}

func (r *room) broadcastPeerState() {
	r.mu.Lock()
	counts := r.peerCountsLocked()
	targets := make([]*peerConn, 0, len(r.peers))
	for p := range r.peers {
		targets = append(targets, p)
	}
	r.mu.Unlock()

	frame, _ := json.Marshal(map[string]any{
		"type":  "peer_state",
		"peers": counts,
		"ts":    time.Now().UnixMilli(),
	})
	for _, p := range targets {
		_ = p.sendText(frame)
	}
}

func (r *room) deliver(channel string, envelope json.RawMessage, sender *peerConn) (int64, int, bool) {
	if channel == "" {
		channel = "default"
	}
	r.mu.Lock()
	r.lastActive = time.Now()
	if !r.allowRateLocked() {
		r.mu.Unlock()
		return 0, 0, false
	}
	r.pruneLocked()
	id := r.nextSeqLocked()
	it := envelopeItem{
		ID:       id,
		Channel:  channel,
		Envelope: envelope,
		TS:       time.Now().UnixMilli(),
	}
	r.items = append(r.items, it)

	targetRole := ""
	if channel == "events" {
		targetRole = "brain"
	} else if channel == "pet" {
		targetRole = "companion"
	}
	targets := make([]*peerConn, 0, len(r.peers))
	for p := range r.peers {
		if p == sender {
			continue
		}
		if targetRole == "" || p.role == targetRole {
			targets = append(targets, p)
		}
	}
	r.mu.Unlock()

	frame, _ := json.Marshal(map[string]any{
		"type":     "envelope",
		"id":       it.ID,
		"channel":  it.Channel,
		"envelope": it.Envelope,
	})
	delivered := 0
	for _, p := range targets {
		if err := p.sendText(frame); err == nil {
			delivered++
		}
	}
	return id, delivered, true
}

type hub struct {
	mu          sync.Mutex
	rooms       map[string]*room
	activeConns atomic.Int64
}

func newHub() *hub {
	h := &hub{rooms: make(map[string]*room)}
	go h.gcLoop()
	return h
}

func (h *hub) getRoom(id string) *room {
	h.mu.Lock()
	defer h.mu.Unlock()
	r, ok := h.rooms[id]
	if !ok {
		r = newRoom(id)
		h.rooms[id] = r
	}
	return r
}

func (h *hub) gcLoop() {
	ticker := time.NewTicker(2 * time.Minute)
	defer ticker.Stop()
	for range ticker.C {
		cutoff := time.Now().Add(-roomIdleTTL)
		h.mu.Lock()
		for id, r := range h.rooms {
			r.mu.Lock()
			idle := len(r.peers) == 0 && r.lastActive.Before(cutoff)
			r.mu.Unlock()
			if idle {
				delete(h.rooms, id)
			}
		}
		h.mu.Unlock()
	}
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (h *hub) handleWS(w http.ResponseWriter, req *http.Request, r *room) {
	role := req.URL.Query().Get("role")
	if role != "brain" && role != "companion" {
		role = "peer"
	}

	r.mu.Lock()
	counts := r.peerCountsLocked()
	if (role == "brain" && counts["brain"] >= maxBrainsPerRoom) ||
		(role == "companion" && counts["companion"] >= maxCompanionsPerRm) {
		r.mu.Unlock()
		writeJSON(w, http.StatusTooManyRequests, map[string]any{"ok": false, "error": "room peer limit reached"})
		return
	}
	r.mu.Unlock()

	ws, err := upgrader.Upgrade(w, req, nil)
	if err != nil {
		return
	}
	ws.SetReadLimit(maxFrameBytes)

	pc := &peerConn{ws: ws, role: role}
	r.mu.Lock()
	r.peers[pc] = struct{}{}
	r.lastActive = time.Now()
	counts = r.peerCountsLocked()
	r.mu.Unlock()
	h.activeConns.Add(1)

	defer func() {
		h.activeConns.Add(-1)
		r.mu.Lock()
		delete(r.peers, pc)
		r.lastActive = time.Now()
		r.mu.Unlock()
		_ = ws.Close()
		r.broadcastPeerState()
	}()

	welcome, _ := json.Marshal(map[string]any{
		"type":  "welcome",
		"role":  role,
		"peers": counts,
		"ts":    time.Now().UnixMilli(),
	})
	_ = pc.sendText(welcome)
	r.broadcastPeerState()

	for {
		_ = ws.SetReadDeadline(time.Now().Add(readIdleTimeout))
		mt, raw, err := ws.ReadMessage()
		if err != nil {
			return
		}
		if mt != websocket.TextMessage && mt != websocket.BinaryMessage {
			continue
		}
		var msg struct {
			Type     string          `json:"type"`
			Channel  string          `json:"channel"`
			Envelope json.RawMessage `json:"envelope"`
		}
		if err := json.Unmarshal(raw, &msg); err != nil {
			continue
		}
		if msg.Type == "ping" {
			r.mu.Lock()
			c := r.peerCountsLocked()
			r.lastActive = time.Now()
			r.mu.Unlock()
			pong, _ := json.Marshal(map[string]any{
				"type":  "pong",
				"peers": c,
				"ts":    time.Now().UnixMilli(),
			})
			_ = pc.sendText(pong)
			continue
		}
		if len(msg.Envelope) > 0 {
			r.deliver(msg.Channel, msg.Envelope, pc)
		}
	}
}

func (h *hub) handleSend(w http.ResponseWriter, req *http.Request, r *room) {
	if req.Method != http.MethodPost {
		writeJSON(w, http.StatusMethodNotAllowed, map[string]any{"ok": false, "error": "method not allowed"})
		return
	}
	req.Body = http.MaxBytesReader(w, req.Body, maxFrameBytes)
	var body struct {
		Channel  string          `json:"channel"`
		Envelope json.RawMessage `json:"envelope"`
	}
	if err := json.NewDecoder(req.Body).Decode(&body); err != nil || len(body.Envelope) == 0 {
		writeJSON(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "envelope required"})
		return
	}
	id, delivered, allowed := r.deliver(body.Channel, body.Envelope, nil)
	if !allowed {
		writeJSON(w, http.StatusTooManyRequests, map[string]any{"ok": false, "error": "rate limit exceeded"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "id": id, "delivered": delivered})
}

func (h *hub) handlePoll(w http.ResponseWriter, req *http.Request, r *room) {
	if req.Method != http.MethodGet {
		writeJSON(w, http.StatusMethodNotAllowed, map[string]any{"ok": false, "error": "method not allowed"})
		return
	}
	channel := req.URL.Query().Get("channel")
	if channel == "" {
		channel = "default"
	}
	since, _ := strconv.ParseInt(req.URL.Query().Get("since"), 10, 64)

	r.mu.Lock()
	r.pruneLocked()
	r.lastActive = time.Now()
	if since < 0 || since > r.seq {
		since = 0
	}
	matched := make([]envelopeItem, 0)
	for _, it := range r.items {
		if it.Channel == channel && it.ID > since {
			matched = append(matched, it)
		}
	}
	cursor := since
	if len(matched) > 0 {
		cursor = matched[len(matched)-1].ID
	} else if cursor > r.seq {
		cursor = r.seq
	}
	peers := r.peerCountsLocked()
	r.mu.Unlock()

	writeJSON(w, http.StatusOK, map[string]any{
		"ok":     true,
		"cursor": cursor,
		"items":  matched,
		"peers":  peers,
	})
}

func (h *hub) ServeHTTP(w http.ResponseWriter, req *http.Request) {
	if req.URL.Path == "/" || req.URL.Path == "/health" {
		h.mu.Lock()
		rooms := len(h.rooms)
		h.mu.Unlock()
		writeJSON(w, http.StatusOK, map[string]any{
			"ok":           true,
			"service":      "onlywhen-relay",
			"ws":           true,
			"protocol":     2,
			"active_rooms": rooms,
			"active_conns": h.activeConns.Load(),
		})
		return
	}
	m := roomPathRe.FindStringSubmatch(req.URL.Path)
	if m == nil {
		http.NotFound(w, req)
		return
	}
	r := h.getRoom(m[1])
	switch m[2] {
	case "ws":
		h.handleWS(w, req, r)
	case "send":
		h.handleSend(w, req, r)
	case "poll":
		h.handlePoll(w, req, r)
	}
}

func main() {
	addr := flag.String("listen", "127.0.0.1:8787", "listen address")
	flag.Parse()

	srv := &http.Server{
		Addr:              *addr,
		Handler:           newHub(),
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Printf("onlywhen-relay listening on %s", *addr)
	if err := srv.ListenAndServe(); err != nil {
		log.Fatal(err)
	}
}
