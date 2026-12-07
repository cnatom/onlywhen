"""Minimalist white bubble desktop pet (default) with optional Codex v1/v2 spritesheet support."""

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
    padding: 14px;
  }
  .bubble {
    max-width: 268px;
    background: rgba(11, 10, 9, 0.94);
    color: #efece4;
    border: 1px solid rgba(239, 236, 228, 0.18);
    border-left: 2.5px solid #c83e2b;
    border-radius: 10px;
    padding: 10px 13px;
    margin-bottom: 10px;
    font-size: 13px;
    line-height: 1.5;
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.38);
    opacity: 0;
    transform: translateY(6px) scale(0.97);
    pointer-events: none;
    transition: opacity 0.22s ease, transform 0.22s ease;
  }
  .bubble.show { opacity: 1; transform: translateY(0) scale(1); pointer-events: auto; }
  .bubble-title {
    font-size: 10.5px; letter-spacing: 0.06em; text-transform: uppercase;
    color: #c83e2b; margin-bottom: 4px; font-family: ui-monospace, Menlo, monospace;
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
  }
  .bubble-close {
    background: none; border: 0; color: rgba(239,236,228,0.45);
    cursor: pointer; font-size: 14px; padding: 0 2px; line-height: 1;
  }
  .bubble-close:hover { color: #efece4; }

  .pet-box {
    position: relative;
    width: 96px; height: 96px;
    cursor: grab;
    -webkit-app-region: drag;
    display: flex; align-items: center; justify-content: center;
  }
  .pet-box:active { cursor: grabbing; }

  /* Cute minimalist white bubble creature */
  .white-pet {
    width: 84px; height: 84px;
    transform-origin: center bottom;
    animation: floatIdle 3.2s ease-in-out infinite;
    filter: drop-shadow(0 8px 18px rgba(0, 0, 0, 0.22));
    transition: transform 0.2s ease;
  }
  .white-pet.state-jumping { animation: cuteHop 0.55s ease-in-out infinite; }
  .white-pet.state-waving,
  .white-pet.state-waiting { animation: talkBounce 0.9s ease-in-out infinite; }
  .white-pet.state-review,
  .white-pet.state-running { animation: thinkSway 1.2s ease-in-out infinite; }
  .white-pet.state-failed { animation: gentleShake 0.45s ease-in-out 3; }

  .eye { transform-origin: center; animation: blink 4.6s infinite; }
  .white-pet.state-review .eyes,
  .white-pet.state-running .eyes { animation: lookAround 1.8s ease-in-out infinite; }
  .happy-eyes { display: none; }
  .white-pet.state-jumping .normal-eyes,
  .white-pet.state-waving .normal-eyes { display: none; }
  .white-pet.state-jumping .happy-eyes,
  .white-pet.state-waving .happy-eyes { display: block; }

  .think-dots { opacity: 0; transition: opacity 0.2s; }
  .white-pet.state-review .think-dots,
  .white-pet.state-running .think-dots { opacity: 1; }

  .pet-sprite {
    display: none;
    width: 100%; height: 100%;
    background-repeat: no-repeat;
    filter: drop-shadow(0 8px 14px rgba(0,0,0,0.28));
  }

  @keyframes floatIdle {
    0%, 100% { transform: translateY(0) scale(1, 1); }
    50% { transform: translateY(-4px) scale(1.02, 0.985); }
  }
  @keyframes cuteHop {
    0%, 100% { transform: translateY(0) scale(1.04, 0.95); }
    45% { transform: translateY(-10px) scale(0.96, 1.05); }
  }
  @keyframes talkBounce {
    0%, 100% { transform: translateY(0) scale(1, 1); }
    35% { transform: translateY(-5px) scale(1.03, 0.98); }
    70% { transform: translateY(-2px) scale(0.99, 1.02); }
  }
  @keyframes thinkSway {
    0%, 100% { transform: translateY(-2px) rotate(-3deg); }
    50% { transform: translateY(-4px) rotate(3deg); }
  }
  @keyframes gentleShake {
    0%, 100% { transform: translateX(0); }
    25% { transform: translateX(-4px); }
    75% { transform: translateX(4px); }
  }
  @keyframes blink {
    0%, 92%, 100% { transform: scaleY(1); }
    96% { transform: scaleY(0.12); }
  }
  @keyframes lookAround {
    0%, 100% { transform: translateX(0); }
    30% { transform: translateX(-3px); }
    70% { transform: translateX(3px); }
  }

  .menu {
    position: absolute; right: 14px; bottom: 116px;
    background: rgba(11, 10, 9, 0.96);
    border: 1px solid rgba(239,236,228,0.2);
    border-radius: 8px;
    padding: 6px; display: none; flex-direction: column; gap: 3px;
    min-width: 174px; z-index: 20;
    box-shadow: 0 12px 28px rgba(0,0,0,0.48);
  }
  .menu.open { display: flex; }
  .menu button {
    background: transparent; border: 0; color: #efece4; border-radius: 5px;
    text-align: left; padding: 6px 9px; font-size: 12px; cursor: pointer;
    font-family: ui-monospace, Menlo, monospace;
  }
  .menu button:hover { background: rgba(200,62,43,0.24); }
</style>
</head>
<body>
<div class="stage">
  <div class="menu" id="menu">
    <button type="button" onclick="setMode('silent')">Mode: Silence-First</button>
    <button type="button" onclick="setMode('companion')">Mode: Companion</button>
    <button type="button" onclick="testBubble()">Test Bubble</button>
  </div>

  <div class="bubble" id="bubble">
    <div class="bubble-title">
      <span id="b-title">ONLYWHEN</span>
      <button class="bubble-close" type="button" onclick="hideBubble()">×</button>
    </div>
    <div id="b-text"></div>
  </div>

  <div class="pet-box" id="pet-box" title="OnlyWhen · Click for menu">
    <svg class="white-pet state-idle" id="white-pet" viewBox="0 0 100 100" fill="none" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <radialGradient id="bubbleGrad" cx="35%" cy="28%" r="72%">
          <stop offset="0%" stop-color="#ffffff"/>
          <stop offset="78%" stop-color="#f6f3ec"/>
          <stop offset="100%" stop-color="#e9e4da"/>
        </radialGradient>
      </defs>
      <!-- Soft minimalist white speech-bubble body -->
      <path d="M50 14 C72 14 86 28 86 48 C86 68 72 80 50 80 C43 80 37 78.8 32 76.6 L20 83 L24.5 71.5 C18 65.5 14 57.5 14 48 C14 28 28 14 50 14 Z"
            fill="url(#bubbleGrad)" stroke="rgba(20,18,16,0.12)" stroke-width="1.5"/>
      <!-- Soft glass specular highlight -->
      <ellipse cx="35" cy="28" rx="9" ry="4.5" transform="rotate(-22 35 28)" fill="#ffffff" fill-opacity="0.88"/>
      <!-- Subtle rosy cheeks -->
      <ellipse cx="31" cy="54" rx="4.2" ry="2.4" fill="#c83e2b" fill-opacity="0.22"/>
      <ellipse cx="69" cy="54" rx="4.2" ry="2.4" fill="#c83e2b" fill-opacity="0.22"/>
      <!-- Normal blinking eyes -->
      <g class="eyes normal-eyes">
        <ellipse class="eye" cx="39" cy="48" rx="3.2" ry="3.8" fill="#181614"/>
        <circle cx="40.1" cy="46.6" r="1.1" fill="#ffffff"/>
        <ellipse class="eye" cx="61" cy="48" rx="3.2" ry="3.8" fill="#181614"/>
        <circle cx="62.1" cy="46.6" r="1.1" fill="#ffffff"/>
        <!-- Tiny gentle smile -->
        <path d="M46.5 55.5 Q50 58.2 53.5 55.5" stroke="#181614" stroke-width="1.8" stroke-linecap="round" fill="none"/>
      </g>
      <!-- Happy curved eyes on hover/speak -->
      <g class="eyes happy-eyes">
        <path d="M35.5 49 Q39 44.5 42.5 49" stroke="#181614" stroke-width="2.1" stroke-linecap="round" fill="none"/>
        <path d="M57.5 49 Q61 44.5 64.5 49" stroke="#181614" stroke-width="2.1" stroke-linecap="round" fill="none"/>
        <path d="M46 55 Q50 59.5 54 55" stroke="#181614" stroke-width="1.9" stroke-linecap="round" fill="none"/>
      </g>
      <!-- Tiny cinnabar dot when listening / thinking -->
      <g class="think-dots">
        <circle cx="76" cy="24" r="4.5" fill="#c83e2b"/>
      </g>
    </svg>
    <div class="pet-sprite" id="pet-sprite"></div>
  </div>
</div>

<script>
const petSvg = document.getElementById('white-pet');
const bubbleEl = document.getElementById('bubble');
const menuEl = document.getElementById('menu');

let curState = 'idle';
let stateTimer = null;
let bubbleTimer = null;

function playState(state, durationMs = 3600) {
  curState = state || 'idle';
  petSvg.className.baseVal = 'white-pet state-' + curState;
  if (stateTimer) clearTimeout(stateTimer);
  if (curState !== 'idle' && durationMs > 0) {
    stateTimer = setTimeout(() => playState('idle', 0), durationMs);
  }
}

function showBubble(title, text, ttlSec = 12) {
  document.getElementById('b-title').textContent = title || 'ONLYWHEN';
  document.getElementById('b-text').textContent = text || '';
  bubbleEl.classList.add('show');
  if (bubbleTimer) clearTimeout(bubbleTimer);
  bubbleTimer = setTimeout(hideBubble, Math.max(4, ttlSec) * 1000);
}
function hideBubble() { bubbleEl.classList.remove('show'); }

async function setMode(mode) {
  menuEl.classList.remove('open');
  await fetch('/api/pet/mode', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ mode })
  });
  playState('waving', 2400);
  showBubble(
    'MODE',
    mode === 'companion' ? '已切到陪聊模式：聊天时我会在一旁实时搭话。' : '已切回静默模式：平时安静待机，只在重要时开口。',
    6
  );
}
async function testBubble() {
  menuEl.classList.remove('open');
  await fetch('/api/pet/say', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ title: 'ONLYWHEN', text: '我在这里安静听着，有要紧事我会第一时间提醒你。' })
  });
}

const petBox = document.getElementById('pet-box');
const bridge = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.petBridge;
let isDragging = false;
let didDrag = false;
let downX = 0;
let downY = 0;

petBox.addEventListener('mouseenter', () => {
  if (!isDragging && curState === 'idle') playState('jumping', 1100);
});
petBox.addEventListener('mousedown', (e) => {
  if (e.button !== 0) return;
  isDragging = true;
  didDrag = false;
  downX = e.screenX;
  downY = e.screenY;
  if (bridge) bridge.postMessage({ type: 'dragStart' });
});
window.addEventListener('mousemove', (e) => {
  if (!isDragging) return;
  if (Math.hypot(e.screenX - downX, e.screenY - downY) > 4) {
    didDrag = true;
    menuEl.classList.remove('open');
  }
  if (didDrag && bridge) bridge.postMessage({ type: 'dragMove' });
});
window.addEventListener('mouseup', () => {
  if (!isDragging) return;
  isDragging = false;
  if (bridge) bridge.postMessage({ type: 'dragEnd' });
});
petBox.addEventListener('click', (e) => {
  e.stopPropagation();
  if (didDrag) { didDrag = false; return; }
  menuEl.classList.toggle('open');
});
document.addEventListener('click', () => menuEl.classList.remove('open'));

function connectStream() {
  const es = new EventSource('/api/pet/stream');
  es.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'bubble') {
        playState(msg.state || 'waving', Math.max(3000, (msg.ttl_sec || 10) * 1000));
        showBubble(msg.title || 'ONLYWHEN', msg.text || '', msg.ttl_sec || 12);
      } else if (msg.type === 'state') {
        playState(msg.state || 'idle', msg.state === 'idle' ? 0 : 4000);
      }
    } catch (_) {}
  };
  es.onerror = () => {
    es.close();
    setTimeout(connectStream, 3000);
  };
}

connectStream();
</script>
</body>
</html>
"""
