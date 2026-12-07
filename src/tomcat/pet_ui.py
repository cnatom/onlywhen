"""Codex-standard desktop pet renderer page (served at ``/pet`` and embedded in macOS OnlyWhenPet)."""

from __future__ import annotations

PET_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OnlyWhen Pet</title>
<style>
  * { box-sizing: border-box; user-select: none; -webkit-user-select: none; }
  html, body {
    margin: 0; padding: 0; width: 100%; height: 100%;
    background: transparent; overflow: hidden;
    font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Segoe UI', sans-serif;
  }
  .stage {
    position: relative; width: 100%; height: 100%;
    display: flex; flex-direction: column; align-items: flex-end; justify-content: flex-end;
    padding: 12px;
  }
  .bubble {
    max-width: 268px;
    background: rgba(11, 10, 9, 0.94);
    color: #efece4;
    border: 1px solid rgba(239, 236, 228, 0.2);
    border-left: 2.5px solid #c83e2b;
    padding: 10px 13px;
    margin-bottom: 8px;
    font-size: 13px;
    line-height: 1.5;
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
    opacity: 0;
    transform: translateY(6px);
    pointer-events: none;
    transition: opacity 0.22s ease, transform 0.22s ease;
  }
  .bubble.show { opacity: 1; transform: translateY(0); pointer-events: auto; }
  .bubble-title {
    font-size: 11px; letter-spacing: 0.06em; text-transform: uppercase;
    color: #c83e2b; margin-bottom: 4px; font-family: ui-monospace, Menlo, monospace;
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
  }
  .bubble-close {
    background: none; border: 0; color: rgba(239,236,228,0.45);
    cursor: pointer; font-size: 13px; padding: 0 2px; line-height: 1;
  }
  .bubble-close:hover { color: #efece4; }
  .pet-box {
    position: relative;
    width: 116px; height: 126px;
    cursor: grab;
    -webkit-app-region: drag;
  }
  .pet-box:active { cursor: grabbing; }
  .pet-sprite {
    width: 100%; height: 100%;
    background-repeat: no-repeat;
    image-rendering: auto;
    filter: drop-shadow(0 8px 14px rgba(0,0,0,0.28));
  }
  .pet-fallback {
    width: 72px; height: 72px; margin: 28px auto 0;
    border-radius: 50%; background: #0b0a09;
    border: 1.5px solid rgba(239,236,228,0.25);
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 8px 20px rgba(0,0,0,0.4);
  }
  .pet-fallback::after {
    content: ""; width: 10px; height: 10px; border-radius: 50%;
    background: #c83e2b; box-shadow: 0 0 12px #c83e2b;
  }
  .status-dot {
    position: absolute; right: 12px; bottom: 8px;
    width: 8px; height: 8px; border-radius: 50%;
    background: rgba(239,236,228,0.35);
    border: 1.5px solid #0b0a09;
    transition: background 0.2s, box-shadow 0.2s;
  }
  .status-dot.active { background: #c83e2b; box-shadow: 0 0 8px #c83e2b; }
  .menu {
    position: absolute; right: 12px; bottom: 138px;
    background: rgba(11, 10, 9, 0.96);
    border: 1px solid rgba(239,236,228,0.2);
    padding: 6px; display: none; flex-direction: column; gap: 4px;
    min-width: 168px; z-index: 20;
    box-shadow: 0 12px 28px rgba(0,0,0,0.5);
  }
  .menu.open { display: flex; }
  .menu button {
    background: transparent; border: 0; color: #efece4;
    text-align: left; padding: 6px 9px; font-size: 12px; cursor: pointer;
    font-family: ui-monospace, Menlo, monospace;
  }
  .menu button:hover { background: rgba(200,62,43,0.22); }
</style>
</head>
<body>
<div class="stage">
  <div class="menu" id="menu">
    <button type="button" onclick="setMode('silent')">Mode: Silence-First</button>
    <button type="button" onclick="setMode('companion')">Mode: Companion</button>
    <button type="button" onclick="cyclePet()">Switch Codex Pet</button>
    <button type="button" onclick="testBubble()">Test Bubble</button>
  </div>

  <div class="bubble" id="bubble">
    <div class="bubble-title">
      <span id="b-title">ONLYWHEN</span>
      <button class="bubble-close" type="button" onclick="hideBubble()">×</button>
    </div>
    <div id="b-text"></div>
  </div>

  <div class="pet-box" id="pet-box" title="Click for menu · Hover to greet">
    <div class="pet-sprite" id="pet-sprite"></div>
    <div class="status-dot" id="status-dot"></div>
  </div>
</div>

<script>
// Exact Codex / ChatGPT Pet Sprite Spec (v1: 8x9, v2: 8x11, 192x208 cells)
const COLS = 8;
const IDLE_BASE = [
  { r: 0, c: 0, ms: 280 }, { r: 0, c: 1, ms: 110 }, { r: 0, c: 2, ms: 110 },
  { r: 0, c: 3, ms: 140 }, { r: 0, c: 4, ms: 140 }, { r: 0, c: 5, ms: 320 }
];
const IDLE_SLOW = IDLE_BASE.map(f => ({ ...f, ms: f.ms * 5 }));
function rowFrames(row, count, ms, lastMs) {
  return Array.from({ length: count }, (_, i) => ({ r: row, c: i, ms: i === count - 1 ? lastMs : ms }));
}
const ANIM = {
  idle: IDLE_SLOW,
  'running-right': rowFrames(1, 8, 120, 220),
  'running-left': rowFrames(2, 8, 120, 220),
  waving: rowFrames(3, 4, 140, 280),
  jumping: rowFrames(4, 5, 140, 280),
  failed: rowFrames(5, 8, 140, 240),
  waiting: rowFrames(6, 6, 150, 260),
  running: rowFrames(7, 6, 120, 220),
  review: rowFrames(8, 6, 150, 280)
};

let pets = [];
let petIdx = 0;
let rows = 11;
let curState = 'idle';
let animTimer = null;
let bubbleTimer = null;
let frameIdx = 0;
let repeatLeft = 0;

const spriteEl = document.getElementById('pet-sprite');
const dotEl = document.getElementById('status-dot');
const bubbleEl = document.getElementById('bubble');
const menuEl = document.getElementById('menu');

function applyFrame(f) {
  const x = (f.c / (COLS - 1)) * 100;
  const y = (f.r / (rows - 1)) * 100;
  spriteEl.style.backgroundPosition = `${x}% ${y}%`;
}

function playState(state, loops = 3) {
  curState = ANIM[state] ? state : 'idle';
  if (animTimer) clearTimeout(animTimer);
  frameIdx = 0;
  repeatLeft = curState === 'idle' ? -1 : loops;
  dotEl.classList.toggle('active', curState !== 'idle');
  const step = () => {
    const seq = ANIM[curState] || IDLE_SLOW;
    const f = seq[frameIdx];
    applyFrame(f);
    animTimer = setTimeout(() => {
      frameIdx++;
      if (frameIdx >= seq.length) {
        if (repeatLeft > 1) { repeatLeft--; frameIdx = 0; }
        else if (repeatLeft === -1) { frameIdx = 0; }
        else { playState('idle', -1); return; }
      }
      step();
    }, f.ms);
  };
  step();
}

function showBubble(title, text, ttlSec = 12) {
  document.getElementById('b-title').textContent = title || 'ONLYWHEN';
  document.getElementById('b-text').textContent = text || '';
  bubbleEl.classList.add('show');
  if (bubbleTimer) clearTimeout(bubbleTimer);
  bubbleTimer = setTimeout(hideBubble, Math.max(4, ttlSec) * 1000);
}
function hideBubble() { bubbleEl.classList.remove('show'); }

async function loadPets() {
  try {
    const res = await fetch('/api/pet/pets');
    const data = await res.json();
    pets = data.pets || [];
    if (pets.length > 0) {
      selectPet(0);
    } else {
      spriteEl.innerHTML = '<div class="pet-fallback"></div>';
    }
  } catch (_) {
    spriteEl.innerHTML = '<div class="pet-fallback"></div>';
  }
}

function selectPet(idx) {
  petIdx = idx % pets.length;
  const p = pets[petIdx];
  rows = p.rows || 11;
  spriteEl.innerHTML = '';
  spriteEl.style.backgroundImage = `url('/api/pet/sprite/${encodeURIComponent(p.dir_name)}')`;
  spriteEl.style.backgroundSize = `${COLS * 100}% ${rows * 100}%`;
  playState('waving', 2);
}
function cyclePet() {
  menuEl.classList.remove('open');
  if (pets.length > 0) selectPet(petIdx + 1);
}

async function setMode(mode) {
  menuEl.classList.remove('open');
  await fetch('/api/pet/mode', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ mode })
  });
  showBubble('MODE', mode === 'companion' ? 'Companion mode ON — I will whisper alongside your chats.' : 'Silence-first mode ON — I will speak only when it matters.', 6);
}
async function testBubble() {
  menuEl.classList.remove('open');
  await fetch('/api/pet/say', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ title: 'ONLYWHEN', text: 'Listening quietly in the corner. I will speak only when it matters.' })
  });
}

document.getElementById('pet-box').addEventListener('mouseenter', () => {
  if (curState === 'idle') playState('jumping', 1);
});
document.getElementById('pet-box').addEventListener('click', (e) => {
  e.stopPropagation();
  menuEl.classList.toggle('open');
});
document.addEventListener('click', () => menuEl.classList.remove('open'));

function connectStream() {
  const es = new EventSource('/api/pet/stream');
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'bubble') {
        playState(msg.state || 'waving', 3);
        showBubble(msg.title || 'ONLYWHEN', msg.text || '', msg.ttl_sec || 12);
      } else if (msg.type === 'state') {
        playState(msg.state || 'idle', msg.state === 'idle' ? -1 : 4);
      }
    } catch (_) {}
  };
  es.onerror = () => {
    es.close();
    setTimeout(connectStream, 3000);
  };
}

loadPets();
connectStream();
</script>
</body>
</html>
"""
