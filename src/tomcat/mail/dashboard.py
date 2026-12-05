"""Lightweight local-only web dashboard served at ``/ui`` on ``action_server``.

Zero external dependencies or CDNs: single self-contained HTML page with EN/ZH
i18n toggle and up to 5 tabs:
  * Demo Inbox (shown in ``tomcat demo`` mode to preview & click real email cards)
  * Open Loops (view, complete, snooze, create)
  * Timers (view, create, cancel)
  * Decisions (inspect speak/silent reasons + one-click noise feedback)
  * Memory (read & edit ``memories/SECRETARY.md`` with automatic backup)
"""

from __future__ import annotations

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OnlyWhen · Local Console</title>
<style>
  :root {
    --bg: #0b0a09; --card: #13110f; --border: rgba(239,236,228,0.14); --line: rgba(239,236,228,0.09);
    --ink: #efece4; --body: rgba(239,236,228,0.82); --muted: rgba(239,236,228,0.48);
    --accent: #c83e2b; --accent-soft: rgba(200,62,43,0.18); --warn: #d97706; --warn-soft: rgba(217,119,6,0.16);
    --ok: #22c55e; --ok-soft: rgba(34,197,94,0.14); --danger: #f87171;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--body);
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
    line-height: 1.6;
  }
  .wrap { max-width: 980px; margin: 0 auto; padding: 28px 18px 64px; }
  header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 12px; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border); }
  h1 { margin: 0; font-size: 22px; color: var(--ink); font-weight: 500; letter-spacing: 0.01em; }
  h1::before { content: "● "; color: var(--accent); font-size: 14px; vertical-align: middle; margin-right: 4px; }
  .sub { font-size: 12.5px; color: var(--muted); }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 18px; }
  .stat { background: var(--card); border: 1px solid var(--border); border-radius: 4px; padding: 14px 16px; }
  .stat .num { font-size: 24px; font-weight: 500; color: var(--ink); }
  .stat .lbl { font-size: 11.5px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; }
  .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
  .switch { position: relative; display: inline-block; width: 42px; height: 24px; vertical-align: middle; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .slider { position: absolute; cursor: pointer; inset: 0; background: rgba(239,236,228,0.18); border-radius: 999px; transition: .18s; }
  .slider:before { position: absolute; content: ""; height: 18px; width: 18px; left: 3px; bottom: 3px; background: var(--ink); border-radius: 50%; transition: .18s; }
  .switch input:checked + .slider { background: var(--accent); }
  .switch input:checked + .slider:before { transform: translateX(18px); }
  .tab {
    border: 1px solid var(--border); background: var(--card); color: var(--body);
    padding: 7px 14px; border-radius: 2px; cursor: pointer; font-size: 13px; font-weight: 500;
  }
  .tab.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  .panel { display: none; background: var(--card); border: 1px solid var(--border); border-radius: 4px; padding: 20px; }
  .panel.active { display: block; }
  .row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: none; }
  .title { font-weight: 500; color: var(--ink); font-size: 14.5px; }
  .meta { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .badge { display: inline-block; padding: 2px 7px; border-radius: 2px; font-size: 11px; font-weight: 500; margin-right: 6px; letter-spacing: 0.04em; text-transform: uppercase; }
  .b-speak { background: var(--accent-soft); color: #ff8a7a; }
  .b-silent { background: rgba(239,236,228,0.08); color: var(--muted); }
  .b-warn { background: var(--warn-soft); color: #fbbf24; }
  .b-ok { background: var(--ok-soft); color: #4ade80; }
  .btns { display: flex; gap: 6px; flex-shrink: 0; flex-wrap: wrap; }
  button.btn {
    border: 1px solid var(--border); background: transparent; color: var(--body);
    padding: 6px 12px; border-radius: 2px; font-size: 12.5px; cursor: pointer;
  }
  button.btn:hover { border-color: var(--ink); color: var(--ink); }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  button.primary:hover { opacity: 0.92; }
  button.danger { color: var(--danger); border-color: rgba(248,113,113,0.4); }
  form.inline { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
  input, select, textarea {
    border: 1px solid var(--border); border-radius: 2px; padding: 8px 10px;
    font-size: 13.5px; font-family: inherit; color: var(--ink); background: #0d0c0a;
  }
  textarea { width: 100%; min-height: 360px; line-height: 1.65; resize: vertical; }
  .toast { position: fixed; bottom: 20px; right: 20px; background: var(--accent); color: #fff; padding: 10px 16px; border-radius: 2px; font-size: 13px; display: none; z-index: 99; }
  .empty { color: var(--muted); font-size: 14px; padding: 18px 0; text-align: center; }
  .mail-card { border: 1px solid var(--border); border-radius: 4px; margin-bottom: 16px; overflow: hidden; }
  .mail-head { background: #191613; padding: 10px 14px; border-bottom: 1px solid var(--line); font-size: 13px; color: var(--ink); }
  .mail-frame { width: 100%; min-height: 320px; border: 0; background: #f4f5f7; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1 id="h-title">OnlyWhen · Local Console</h1>
      <div class="sub" id="h-sub">Localhost only (127.0.0.1) · Live SQLite &amp; Secretary Memory</div>
    </div>
    <div class="btns">
      <button class="btn" id="lang-btn" onclick="toggleLang()">中文</button>
      <button class="btn" id="refresh-btn" onclick="loadAll()">Refresh</button>
    </div>
  </header>

  <div class="stats">
    <div class="stat"><div class="num" id="s-loops">-</div><div class="lbl" id="lbl-loops">Open Loops</div></div>
    <div class="stat"><div class="num" id="s-timers">-</div><div class="lbl" id="lbl-timers">Active Timers</div></div>
    <div class="stat"><div class="num" id="s-decisions">-</div><div class="lbl" id="lbl-decisions">Decisions</div></div>
    <div class="stat"><div class="num" id="s-mem">-</div><div class="lbl" id="lbl-mem">Memory Chars</div></div>
  </div>

  <div class="tabs">
    <button class="tab" id="tab-inbox" style="display:none" onclick="switchTab('inbox', this)">Demo Inbox</button>
    <button class="tab" id="tab-feed" onclick="switchTab('feed', this)">HTML Feed</button>
    <button class="tab" id="tab-switches" onclick="switchTab('switches', this)">Switches</button>
    <button class="tab" id="tab-harness" onclick="switchTab('harness', this)">Harness</button>
    <button class="tab active" id="tab-loops" onclick="switchTab('loops', this)">Open Loops</button>
    <button class="tab" id="tab-timers" onclick="switchTab('timers', this)">Timers</button>
    <button class="tab" id="tab-decisions" onclick="switchTab('decisions', this)">Decisions</button>
    <button class="tab" id="tab-memory" onclick="switchTab('memory', this)">Memory</button>
    <button class="tab" id="tab-setup" onclick="switchTab('setup', this)">Quick Setup</button>
  </div>

  <section id="p-feed" class="panel">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
      <span class="meta" id="feed-hint">Signals that crossed the threshold and arrived on your HTML Feed surface.</span>
      <a class="btn" href="/feed" target="_blank" style="text-decoration:none;border:1px solid var(--border);padding:5px 10px;border-radius:8px;font-size:13px;color:var(--ink);">Open /feed</a>
    </div>
    <div id="list-feed"></div>
  </section>

  <section id="p-switches" class="panel">
    <div class="title" style="margin-bottom:4px;" id="sw-out-title">Output Surfaces (Independent Switches)</div>
    <div class="meta" style="margin-bottom:12px;" id="sw-out-sub">Every output has its own ON/OFF switch. Turn any surface on or off immediately.</div>
    <div id="list-outputs" style="margin-bottom:22px;"></div>
    <div class="title" style="margin-bottom:4px;" id="sw-in-title">Input Sources</div>
    <div class="meta" style="margin-bottom:12px;" id="sw-in-sub">All enabled inputs are persisted for Dream memory, even when judged silent.</div>
    <div id="list-inputs"></div>
  </section>

  <section id="p-harness" class="panel">
    <div class="title" style="margin-bottom:4px;" id="har-title">Connected Agent Harness</div>
    <div class="meta" style="margin-bottom:14px;" id="har-sub">OnlyWhen connects to your existing Codex, OpenCode, Hermes, or Claude Code installation — no duplicate API keys needed.</div>
    <div id="list-harnesses"></div>
  </section>

  <section id="p-inbox" class="panel">
    <div class="meta" style="margin-bottom:12px;" id="inbox-hint">
      Click any button inside the simulated mobile email cards below — they execute live against this local server!
    </div>
    <div id="list-inbox"></div>
  </section>

  <section id="p-loops" class="panel active">
    <form class="inline" onsubmit="addLoop(event)">
      <input id="l-who" placeholder="Who" style="width:140px">
      <input id="l-what" placeholder="What to follow up (required)" required style="flex:1;min-width:200px">
      <input id="l-due" placeholder="Due YYYY-MM-DD" style="width:150px">
      <button class="btn primary" id="btn-add-loop" type="submit">Add Loop</button>
    </form>
    <div id="list-loops"></div>
  </section>

  <section id="p-timers" class="panel">
    <form class="inline" onsubmit="addTimer(event)">
      <input id="t-at" placeholder="YYYY-MM-DD HH:MM" style="width:200px">
      <input id="t-repeat" placeholder="once / daily 09:00" value="once" style="width:170px">
      <input id="t-intent" placeholder="Intent when due (required)" required style="flex:1;min-width:180px">
      <button class="btn primary" id="btn-add-timer" type="submit">Create Timer</button>
    </form>
    <div id="list-timers"></div>
  </section>

  <section id="p-decisions" class="panel">
    <div id="list-decisions"></div>
  </section>

  <section id="p-memory" class="panel">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
      <span class="meta" id="mem-hint">Previous version is automatically backed up to <code>.state/secretary-backups/</code></span>
      <button class="btn primary" id="btn-save-mem" onclick="saveMemory()">Save Memory</button>
    </div>
    <textarea id="mem-text" placeholder="SECRETARY.md content..."></textarea>
  </section>

  <section id="p-setup" class="panel">
    <div class="title" style="margin-bottom:6px;" id="setup-title">Quick Setup</div>
    <div class="meta" style="margin-bottom:16px;" id="setup-sub">Connect your existing Codex / OpenCode / Hermes / Claude harness (no API key needed), and optionally configure Email.</div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:14px;">
      <div>
        <div class="meta">Agent Harness / 连接的 Harness</div>
        <select id="su-harness" style="width:100%;margin-top:4px;">
          <option value="auto">Auto-detect (Codex / OpenCode / Hermes / Claude)</option>
          <option value="codex">Codex CLI</option>
          <option value="opencode">OpenCode</option>
          <option value="hermes">Hermes Agent</option>
          <option value="claude">Claude Code</option>
          <option value="direct-api">Direct API (Fallback)</option>
        </select>
      </div>
      <div>
        <div class="meta">Email Provider (Optional) / 邮箱服务商（可选）</div>
        <select id="su-mail-preset" style="width:100%;margin-top:4px;" onchange="onPresetChange()"></select>
      </div>
      <div>
        <div class="meta">Your Email (Optional) / 邮箱地址</div>
        <input id="su-email" type="email" placeholder="you@icloud.com" style="width:100%;margin-top:4px;">
      </div>
      <div>
        <div class="meta">App Password (Optional) / 邮箱授权码</div>
        <input id="su-mail-pass" type="password" placeholder="16-char app password" style="width:100%;margin-top:4px;">
      </div>
      <div>
        <div class="meta">Direct API Key (Only for Direct API)</div>
        <input id="su-api-key" type="password" placeholder="sk-... (optional when using Codex/OpenCode/Hermes)" style="width:100%;margin-top:4px;">
      </div>
      <div>
        <div class="meta">Your Name / 怎么称呼你</div>
        <input id="su-name" placeholder="Alex" style="width:100%;margin-top:4px;">
      </div>
    </div>
    <div id="su-hint" class="meta" style="padding:10px 12px;background:rgba(200,62,43,0.1);border-left:2px solid var(--accent);margin-bottom:14px;"></div>
    <div style="display:flex;gap:14px;flex-wrap:wrap;margin-bottom:16px;font-size:13px;">
      <label><input type="checkbox" id="su-imap"> Enable Email Input (IMAP)</label>
      <label><input type="checkbox" id="su-caldav"> Enable iCloud CalDAV</label>
      <label><input type="checkbox" id="su-autoupd" checked> Auto-Update from GitHub</label>
    </div>
    <div class="btns">
      <button class="btn primary" onclick="saveSetup()">1. Save Config</button>
      <button class="btn" onclick="verifySetup()">2. Test Connections</button>
      <button class="btn" onclick="installSvc()">3. Install Background Service</button>
    </div>
    <pre id="su-out" style="margin-top:14px;padding:12px;background:#0d0c0a;border:1px solid var(--border);font-size:12px;overflow:auto;display:none;"></pre>
  </section>
</div>
<div id="toast" class="toast"></div>

<script>
const I18N = {
  zh: {
    title: 'OnlyWhen · 本地控制台', sub: '仅限本机访问（127.0.0.1）· 实时直连 SQLite 与秘书记忆',
    langBtn: 'English', refresh: '刷新数据',
    loops: '待办闭环', timers: '计时器', decisions: '决策日志', memory: '秘书记忆', inbox: '演示收件箱',
    lblLoops: '开放闭环', lblTimers: '活跃计时器', lblDec: '近期决策', lblMem: '记忆字数',
    addLoop: '新增闭环', addTimer: '新建计时器', saveMem: '保存记忆',
    done: '已完成', snooze: '延后24h', cancel: '取消', helpful: '有用', noisy: '太吵',
    emptyLoops: '当前没有开放闭环 🎉', emptyTimers: '暂无计时器', emptyDec: '暂无决策日志',
    inboxHint: '下面是由判断层生成的手机卡片邮件，直接点击里面的按钮可实时闭环并刷新看板：',
    memHint: '保存前会自动备份旧版本至 .state/secretary-backups/'
  },
  en: {
    title: 'OnlyWhen · Local Console', sub: 'Localhost only (127.0.0.1) · Live SQLite & Secretary Memory',
    langBtn: '中文', refresh: 'Refresh',
    loops: 'Open Loops', timers: 'Timers', decisions: 'Decisions', memory: 'Memory', inbox: 'Demo Inbox',
    lblLoops: 'Open Loops', lblTimers: 'Active Timers', lblDec: 'Decisions', lblMem: 'Memory Chars',
    addLoop: 'Add Loop', addTimer: 'Create Timer', saveMem: 'Save Memory',
    done: 'Done', snooze: 'Snooze 24h', cancel: 'Cancel', helpful: 'Helpful', noisy: 'Too Noisy',
    emptyLoops: 'No open loops 🎉', emptyTimers: 'No timers yet', emptyDec: 'No decisions logged yet',
    inboxHint: 'Simulated mobile email cards produced by the judgment layer — click any action button inside to test live:',
    memHint: 'Previous version is automatically backed up to .state/secretary-backups/'
  }
};
let lang = (navigator.language || '').toLowerCase().startsWith('zh') ? 'zh' : 'en';
let demoAutoSwitched = false;

function t(k) { return I18N[lang][k] || k; }
function applyLang() {
  document.getElementById('h-title').textContent = t('title');
  document.getElementById('h-sub').textContent = t('sub');
  document.getElementById('lang-btn').textContent = t('langBtn');
  document.getElementById('refresh-btn').textContent = t('refresh');
  document.getElementById('tab-inbox').textContent = t('inbox');
  document.getElementById('tab-loops').textContent = t('loops');
  document.getElementById('tab-timers').textContent = t('timers');
  document.getElementById('tab-decisions').textContent = t('decisions');
  document.getElementById('tab-memory').textContent = t('memory');
  document.getElementById('lbl-loops').textContent = t('lblLoops');
  document.getElementById('lbl-timers').textContent = t('lblTimers');
  document.getElementById('lbl-decisions').textContent = t('lblDec');
  document.getElementById('lbl-mem').textContent = t('lblMem');
  document.getElementById('btn-add-loop').textContent = t('addLoop');
  document.getElementById('btn-add-timer').textContent = t('addTimer');
  document.getElementById('btn-save-mem').textContent = t('saveMem');
  document.getElementById('inbox-hint').textContent = t('inboxHint');
  document.getElementById('mem-hint').textContent = t('memHint');
}
function toggleLang() { lang = lang === 'zh' ? 'en' : 'zh'; applyLang(); loadAll(); }
function toast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg; el.style.display = 'block';
  setTimeout(() => el.style.display = 'none', 2600);
}
function esc(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function switchTab(id, btn) {
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('p-' + id).classList.add('active');
}
async function api(path, body) {
  const opts = body ? { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) } : {};
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok || data.ok === false) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}
async function loadAll() {
  try {
    const data = await api('/api/overview');
    document.getElementById('s-loops').textContent = data.loops.length;
    document.getElementById('s-timers').textContent = data.timers.filter(x => x.status === 'active').length;
    document.getElementById('s-decisions').textContent = data.decisions.length;
    document.getElementById('s-mem').textContent = (data.memory || '').length;
    document.getElementById('mem-text').value = data.memory || '';

    const inbox = data.demo_inbox || [];
    const tabInbox = document.getElementById('tab-inbox');
    if (inbox.length > 0) {
      tabInbox.style.display = 'inline-block';
      document.getElementById('list-inbox').innerHTML = inbox.map((m, i) => `
        <div class="mail-card">
          <div class="mail-head"><strong>${esc(m.subject)}</strong> <span class="meta">· #${i+1}</span></div>
          <iframe class="mail-frame" sandbox="allow-same-origin allow-popups allow-top-navigation-by-user-activation" srcdoc="${esc(m.html)}"></iframe>
        </div>`).join('');
      if (!demoAutoSwitched) {
        demoAutoSwitched = true;
        switchTab('inbox', tabInbox);
      }
    }

    const lEl = document.getElementById('list-loops');
    lEl.innerHTML = data.loops.length ? data.loops.map(l => `
      <div class="row">
        <div>
          <div class="title">${esc(l.what)}</div>
          <div class="meta">${esc(l.who || 'me')} · ${esc(l.due || '-')} · ${esc(l.id)}</div>
        </div>
        <div class="btns">
          <button class="btn primary" onclick="closeLoop('${esc(l.id)}')">${t('done')}</button>
          <button class="btn" onclick="snoozeLoop('${esc(l.id)}', 24)">${t('snooze')}</button>
        </div>
      </div>`).join('') : `<div class="empty">${t('emptyLoops')}</div>`;

    const tEl = document.getElementById('list-timers');
    tEl.innerHTML = data.timers.length ? data.timers.map(x => `
      <div class="row">
        <div>
          <div class="title"><span class="badge ${x.status==='active'?'b-ok':'b-silent'}">${esc(x.status)}</span>${esc(x.payload)}</div>
          <div class="meta">${esc(x.next_at_iso)} · ${esc(x.repeat_rule)} · fires=${x.fires} · ${esc(x.id)}</div>
        </div>
        <div class="btns">
          ${x.status === 'active' ? `<button class="btn danger" onclick="cancelTimer('${esc(x.id)}')">${t('cancel')}</button>` : ''}
        </div>
      </div>`).join('') : `<div class="empty">${t('emptyTimers')}</div>`;

    const dEl = document.getElementById('list-decisions');
    dEl.innerHTML = data.decisions.length ? data.decisions.map(d => {
      const cls = d.decision === 'speak' ? 'b-speak' : (d.decision === 'silent' ? 'b-silent' : 'b-warn');
      const fb = d.feedback ? `<span class="badge b-warn">${esc(d.feedback)}</span>` : '';
      return `<div class="row">
        <div>
          <div class="title"><span class="badge ${cls}">${esc(d.decision)}</span>${fb}${esc(d.message_subject || d.trigger_kind || 'decision')}</div>
          <div class="meta">${esc(d.ts_iso)} · ${esc(d.trigger_kind)} · ${d.elapsed_ms || 0}ms</div>
          <div style="font-size:13px;margin-top:4px;color:#374151;">${esc(d.reason || d.error || '')}</div>
        </div>
        <div class="btns">
          <button class="btn" onclick="voteDecision('${esc(d.id)}','helpful')">${t('helpful')}</button>
          <button class="btn" onclick="voteDecision('${esc(d.id)}','noisy')">${t('noisy')}</button>
        </div>
      </div>`;
    }).join('') : `<div class="empty">${t('emptyDec')}</div>`;

    const feed = data.feed || [];
    const fEl = document.getElementById('list-feed');
    if (fEl) {
      fEl.innerHTML = feed.length ? feed.map(item => `
        <div class="row">
          <div style="flex:1;">
            <div class="title">${item.urgency === 'urgent' ? '<span class="badge b-warn">URGENT</span>' : ''}${esc(item.subject)}</div>
            <div class="meta">${esc(item.ts_iso)}</div>
            <div style="font-size:13px;margin-top:6px;white-space:pre-wrap;color:#374151;">${esc((item.text_body || '').slice(0, 400))}</div>
          </div>
        </div>`).join('') : '<div class="empty">Silence holds. No signals have crossed the threshold yet.</div>';
    }
    loadSwitches();
    loadHarnesses();
  } catch (e) { toast('Error: ' + e.message); }
}
async function loadSwitches() {
  try {
    const data = await api('/api/outputs');
    const oEl = document.getElementById('list-outputs');
    oEl.innerHTML = (data.outputs || []).map(o => `
      <div class="row">
        <div>
          <div class="title">${esc(o.label)} <span class="badge ${o.configured ? 'b-ok' : 'b-silent'}">${o.configured ? 'configured' : 'not configured'}</span><span class="badge b-silent">min: ${esc(o.min_urgency)}</span></div>
          <div class="meta">id: ${esc(o.name)}</div>
        </div>
        <div class="btns" style="align-items:center;">
          ${o.configured ? `<button class="btn" onclick="testOutput('${esc(o.name)}')">Test</button>` : ''}
          <label class="switch">
            <input type="checkbox" ${o.enabled ? 'checked' : ''} onchange="toggleOutput('${esc(o.name)}', this.checked)">
            <span class="slider"></span>
          </label>
        </div>
      </div>`).join('') || '<div class="empty">No outputs registered</div>';
    const iEl = document.getElementById('list-inputs');
    iEl.innerHTML = (data.inputs || []).map(inp => `
      <div class="row">
        <div class="title">${esc(inp.label || inp.name)} <span class="badge b-silent">INPUT</span>${inp.tier ? `<span class="badge b-silent">${esc(inp.tier)}</span>` : ''}</div>
        <label class="switch">
          <input type="checkbox" ${inp.enabled ? 'checked' : ''} onchange="toggleInput('${esc(inp.name)}', this.checked)">
          <span class="slider"></span>
        </label>
      </div>`).join('') || '<div class="empty">No input plugins discovered</div>';
  } catch (_) {}
}
async function toggleOutput(name, enabled) {
  try { await api('/api/outputs/toggle', { name, enabled }); toast(name + ': ' + (enabled ? 'ON' : 'OFF')); } catch (e) { toast(e.message); loadSwitches(); }
}
async function testOutput(name) {
  try { const res = await api('/api/outputs/test', { name }); toast('Sent via ' + name + ' (' + res.receipt + ')'); loadAll(); } catch (e) { toast(e.message); }
}
async function toggleInput(name, enabled) {
  try { await api('/api/inputs/toggle', { name, enabled }); toast(name + ': ' + (enabled ? 'ON' : 'OFF')); } catch (e) { toast(e.message); loadSwitches(); }
}
async function loadHarnesses() {
  try {
    const data = await api('/api/harnesses');
    const hEl = document.getElementById('list-harnesses');
    hEl.innerHTML = (data.harnesses || []).map(h => {
      const isActive = h.name === data.active;
      const badge = h.installed
        ? (h.authenticated ? '<span class="badge b-ok">ready</span>' : '<span class="badge b-warn">needs login</span>')
        : '<span class="badge b-silent">not installed</span>';
      return `<div class="row">
        <div>
          <div class="title">${esc(h.label)} ${isActive ? '<span class="badge b-speak">ACTIVE</span>' : ''}${badge}</div>
          <div class="meta">${esc(h.version || h.binary_path || '')} · ${esc(h.detail)}</div>
        </div>
        <div class="btns">
          ${isActive ? '' : `<button class="btn primary" onclick="useHarness('${esc(h.name)}')">Use</button>`}
        </div>
      </div>`;
    }).join('');
  } catch (_) {}
}
async function useHarness(provider) {
  try { await api('/api/harnesses/use', { provider }); toast('Switched harness to ' + provider); loadHarnesses(); } catch (e) { toast(e.message); }
}
async function addLoop(e) {
  e.preventDefault();
  try {
    await api('/api/loops', { who: document.getElementById('l-who').value, what: document.getElementById('l-what').value, due: document.getElementById('l-due').value });
    document.getElementById('l-who').value = ''; document.getElementById('l-what').value = ''; document.getElementById('l-due').value = '';
    toast('OK'); loadAll();
  } catch (err) { toast(err.message); }
}
async function closeLoop(id) {
  try { await api('/api/loops/close', { id }); toast('Closed'); loadAll(); } catch (err) { toast(err.message); }
}
async function snoozeLoop(id, hours) {
  try { await api('/api/loops/snooze', { id, hours }); toast('Snoozed'); loadAll(); } catch (err) { toast(err.message); }
}
async function addTimer(e) {
  e.preventDefault();
  try {
    await api('/api/timers', { at: document.getElementById('t-at').value, repeat: document.getElementById('t-repeat').value, intent: document.getElementById('t-intent').value });
    document.getElementById('t-intent').value = ''; toast('Created'); loadAll();
  } catch (err) { toast(err.message); }
}
async function cancelTimer(id) {
  try { await api('/api/timers/cancel', { id }); toast('Cancelled'); loadAll(); } catch (err) { toast(err.message); }
}
async function voteDecision(id, vote) {
  try { await api('/api/decisions/feedback', { decision_id: id, vote }); toast('Saved for next Dream cycle'); loadAll(); } catch (err) { toast(err.message); }
}
async function saveMemory() {
  try { await api('/api/memory', { content: document.getElementById('mem-text').value }); toast('Saved & backed up'); loadAll(); } catch (err) { toast(err.message); }
}
let setupPresets = null;
async function loadSetupPresets() {
  try {
    setupPresets = await api('/api/setup/presets');
    const ms = document.getElementById('su-mail-preset');
    ms.innerHTML = Object.entries(setupPresets.mail_presets).map(([k, v]) => `<option value="${esc(k)}">${esc(v.label)}</option>`).join('');
    const ls = document.getElementById('su-model-preset');
    if (ls) ls.innerHTML = Object.entries(setupPresets.model_presets).map(([k, v]) => `<option value="${esc(k)}">${esc(v.label)}</option>`).join('');
    onPresetChange();
    if (!setupPresets.configured && window.location.hash === '#setup') {
      switchTab('setup', document.getElementById('tab-setup'));
    }
  } catch (_) {}
}
function onPresetChange() {
  if (!setupPresets) return;
  const k = document.getElementById('su-mail-preset').value;
  const p = setupPresets.mail_presets[k];
  document.getElementById('su-hint').textContent = p ? (lang === 'zh' ? p.hint_zh : p.hint_en) : '';
}
function showSetupOut(obj) {
  const el = document.getElementById('su-out');
  el.style.display = 'block';
  el.textContent = JSON.stringify(obj, null, 2);
}
async function saveSetup() {
  try {
    const res = await api('/api/setup/save', {
      harness_provider: document.getElementById('su-harness').value,
      mail_preset: document.getElementById('su-mail-preset').value,
      email: document.getElementById('su-email').value,
      mail_password: document.getElementById('su-mail-pass').value,
      api_key: document.getElementById('su-api-key').value,
      user_name: document.getElementById('su-name').value || 'User',
      enable_imap: document.getElementById('su-imap').checked,
      enable_caldav: document.getElementById('su-caldav').checked,
      auto_update: document.getElementById('su-autoupd').checked
    });
    showSetupOut(res); toast('Config saved!');
  } catch (e) { toast(e.message); }
}
async function verifySetup() {
  try { toast('Testing...'); const res = await api('/api/setup/verify', {}); showSetupOut(res); toast('Verify finished'); } catch (e) { toast(e.message); }
}
async function sendWelcome() {
  try { const res = await api('/api/setup/welcome', {}); showSetupOut(res); toast('Welcome card sent!'); } catch (e) { toast(e.message); }
}
async function installSvc() {
  try { const res = await api('/api/setup/install-service', {}); showSetupOut(res); toast('Background services installed!'); } catch (e) { toast(e.message); }
}
applyLang();
loadAll();
loadSetupPresets();
</script>
</body>
</html>
"""
