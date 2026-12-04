"""Lightweight local-only web dashboard served at ``/ui`` on ``action_server``.

Zero external dependencies or CDNs: single self-contained HTML page with 4 tabs:
  1. 待办闭环 (Loops)    — view, complete, snooze, create
  2. 计时器 (Timers)     — view, create, cancel
  3. 决策日志 (Decisions) — inspect speak/silent reasons + one-click noise feedback
  4. 秘书记忆 (Memory)    — read & edit ``memories/SECRETARY.md`` with automatic backup
"""

from __future__ import annotations

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>汤姆猫 · 本地控制台</title>
<style>
  :root {
    --bg: #f5f6f8; --card: #ffffff; --border: #e5e7eb; --line: #eceef2;
    --ink: #111827; --body: #1f2937; --muted: #6b7280;
    --accent: #0a66c2; --accent-soft: #f0f6ff; --warn: #b45309; --warn-soft: #fff8ec;
    --ok: #15803d; --ok-soft: #f0fdf4; --danger: #b91c1c;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--body);
    font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif;
    line-height: 1.6;
  }
  .wrap { max-width: 960px; margin: 0 auto; padding: 24px 16px 64px; }
  header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 12px; margin-bottom: 18px; }
  h1 { margin: 0; font-size: 22px; color: var(--ink); font-weight: 600; }
  .sub { font-size: 13px; color: var(--muted); }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 18px; }
  .stat { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }
  .stat .num { font-size: 24px; font-weight: 600; color: var(--ink); }
  .stat .lbl { font-size: 12px; color: var(--muted); }
  .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
  .tab {
    border: 1px solid var(--border); background: var(--card); color: var(--body);
    padding: 8px 16px; border-radius: 999px; cursor: pointer; font-size: 14px; font-weight: 500;
  }
  .tab.active { background: var(--accent); border-color: var(--accent); color: #fff; }
  .panel { display: none; background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 20px; }
  .panel.active { display: block; }
  .row { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: none; }
  .title { font-weight: 600; color: var(--ink); font-size: 15px; }
  .meta { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 12px; font-weight: 500; margin-right: 6px; }
  .b-speak { background: var(--accent-soft); color: var(--accent); }
  .b-silent { background: #f3f4f6; color: var(--muted); }
  .b-warn { background: var(--warn-soft); color: var(--warn); }
  .b-ok { background: var(--ok-soft); color: var(--ok); }
  .btns { display: flex; gap: 6px; flex-shrink: 0; flex-wrap: wrap; }
  button.btn {
    border: 1px solid var(--border); background: #fff; color: var(--body);
    padding: 6px 12px; border-radius: 8px; font-size: 13px; cursor: pointer;
  }
  button.btn:hover { background: #f9fafb; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  button.primary:hover { opacity: 0.92; }
  button.danger { color: var(--danger); border-color: #fecaca; }
  form.inline { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
  input, select, textarea {
    border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px;
    font-size: 14px; font-family: inherit; color: var(--ink); background: #fff;
  }
  textarea { width: 100%; min-height: 360px; line-height: 1.65; resize: vertical; }
  .toast { position: fixed; bottom: 20px; right: 20px; background: var(--ink); color: #fff; padding: 10px 16px; border-radius: 10px; font-size: 13px; display: none; }
  .empty { color: var(--muted); font-size: 14px; padding: 18px 0; text-align: center; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>🐱 汤姆猫 · 本地控制台</h1>
      <div class="sub">仅限本机访问（127.0.0.1）· 实时直连 SQLite 与秘书记忆</div>
    </div>
    <button class="btn" onclick="loadAll()">刷新数据</button>
  </header>

  <div class="stats">
    <div class="stat"><div class="num" id="s-loops">-</div><div class="lbl">开放闭环</div></div>
    <div class="stat"><div class="num" id="s-timers">-</div><div class="lbl">活跃计时器</div></div>
    <div class="stat"><div class="num" id="s-decisions">-</div><div class="lbl">近期决策</div></div>
    <div class="stat"><div class="num" id="s-mem">-</div><div class="lbl">记忆字数</div></div>
  </div>

  <div class="tabs">
    <button class="tab active" onclick="switchTab('loops', this)">待办闭环</button>
    <button class="tab" onclick="switchTab('timers', this)">计时器</button>
    <button class="tab" onclick="switchTab('decisions', this)">决策日志</button>
    <button class="tab" onclick="switchTab('memory', this)">秘书记忆</button>
  </div>

  <section id="p-loops" class="panel active">
    <form class="inline" onsubmit="addLoop(event)">
      <input id="l-who" placeholder="对象（如 张三）" style="width:140px">
      <input id="l-what" placeholder="待跟进事项（必填）" required style="flex:1;min-width:200px">
      <input id="l-due" placeholder="截止 YYYY-MM-DD" style="width:150px">
      <button class="btn primary" type="submit">新增闭环</button>
    </form>
    <div id="list-loops"></div>
  </section>

  <section id="p-timers" class="panel">
    <form class="inline" onsubmit="addTimer(event)">
      <input id="t-at" placeholder="触发时间 YYYY-MM-DD HH:MM" style="width:200px">
      <input id="t-repeat" placeholder="循环（once / daily 09:00）" value="once" style="width:170px">
      <input id="t-intent" placeholder="到点做什么（必填）" required style="flex:1;min-width:180px">
      <button class="btn primary" type="submit">新建计时器</button>
    </form>
    <div id="list-timers"></div>
  </section>

  <section id="p-decisions" class="panel">
    <div id="list-decisions"></div>
  </section>

  <section id="p-memory" class="panel">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
      <span class="meta">保存前会自动备份旧版本至 <code>.state/secretary-backups/</code></span>
      <button class="btn primary" onclick="saveMemory()">保存记忆</button>
    </div>
    <textarea id="mem-text" placeholder="尚无秘书记忆，可在 Dream 自动整理后查看或手动编写…"></textarea>
  </section>
</div>
<div id="toast" class="toast"></div>

<script>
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
    document.getElementById('s-timers').textContent = data.timers.filter(t => t.status === 'active').length;
    document.getElementById('s-decisions').textContent = data.decisions.length;
    document.getElementById('s-mem').textContent = (data.memory || '').length;
    document.getElementById('mem-text').value = data.memory || '';

    const lEl = document.getElementById('list-loops');
    lEl.innerHTML = data.loops.length ? data.loops.map(l => `
      <div class="row">
        <div>
          <div class="title">${esc(l.what)}</div>
          <div class="meta">对象：${esc(l.who || '我')} · 截止：${esc(l.due || '未设')} · ID：${esc(l.id)}</div>
        </div>
        <div class="btns">
          <button class="btn primary" onclick="closeLoop('${esc(l.id)}')">已完成</button>
          <button class="btn" onclick="snoozeLoop('${esc(l.id)}', 24)">延后24h</button>
        </div>
      </div>`).join('') : '<div class="empty">当前没有开放闭环 🎉</div>';

    const tEl = document.getElementById('list-timers');
    tEl.innerHTML = data.timers.length ? data.timers.map(t => `
      <div class="row">
        <div>
          <div class="title"><span class="badge ${t.status==='active'?'b-ok':'b-silent'}">${esc(t.status)}</span>${esc(t.payload)}</div>
          <div class="meta">下次触发：${esc(t.next_at_iso)} · 规则：${esc(t.repeat_rule)} · 已触发 ${t.fires} 次 · ${esc(t.id)}</div>
        </div>
        <div class="btns">
          ${t.status === 'active' ? `<button class="btn danger" onclick="cancelTimer('${esc(t.id)}')">取消</button>` : ''}
        </div>
      </div>`).join('') : '<div class="empty">暂无计时器</div>';

    const dEl = document.getElementById('list-decisions');
    dEl.innerHTML = data.decisions.length ? data.decisions.map(d => {
      const cls = d.decision === 'speak' ? 'b-speak' : (d.decision === 'silent' ? 'b-silent' : 'b-warn');
      const fb = d.feedback ? `<span class="badge b-warn">反馈:${esc(d.feedback)}</span>` : '';
      return `<div class="row">
        <div>
          <div class="title"><span class="badge ${cls}">${esc(d.decision)}</span>${fb}${esc(d.message_subject || d.trigger_kind || '决策')}</div>
          <div class="meta">${esc(d.ts_iso)} · 触发：${esc(d.trigger_kind)} · 耗时 ${d.elapsed_ms || 0}ms</div>
          <div style="font-size:13px;margin-top:4px;color:#374151;">${esc(d.reason || d.error || '')}</div>
        </div>
        <div class="btns">
          <button class="btn" onclick="voteDecision('${esc(d.id)}','helpful')">有用</button>
          <button class="btn" onclick="voteDecision('${esc(d.id)}','noisy')">太吵</button>
        </div>
      </div>`;
    }).join('') : '<div class="empty">暂无决策日志</div>';
  } catch (e) { toast('加载失败：' + e.message); }
}
async function addLoop(e) {
  e.preventDefault();
  try {
    await api('/api/loops', { who: document.getElementById('l-who').value, what: document.getElementById('l-what').value, due: document.getElementById('l-due').value });
    document.getElementById('l-who').value = ''; document.getElementById('l-what').value = ''; document.getElementById('l-due').value = '';
    toast('已新增闭环'); loadAll();
  } catch (err) { toast(err.message); }
}
async function closeLoop(id) {
  try { await api('/api/loops/close', { id }); toast('已关闭闭环'); loadAll(); } catch (err) { toast(err.message); }
}
async function snoozeLoop(id, hours) {
  try { await api('/api/loops/snooze', { id, hours }); toast('已延后 ' + hours + ' 小时'); loadAll(); } catch (err) { toast(err.message); }
}
async function addTimer(e) {
  e.preventDefault();
  try {
    await api('/api/timers', { at: document.getElementById('t-at').value, repeat: document.getElementById('t-repeat').value, intent: document.getElementById('t-intent').value });
    document.getElementById('t-intent').value = ''; toast('已创建计时器'); loadAll();
  } catch (err) { toast(err.message); }
}
async function cancelTimer(id) {
  try { await api('/api/timers/cancel', { id }); toast('已取消计时器'); loadAll(); } catch (err) { toast(err.message); }
}
async function voteDecision(id, vote) {
  try { await api('/api/decisions/feedback', { decision_id: id, vote }); toast('已记录反馈，将在下次 Dream 融入记忆'); loadAll(); } catch (err) { toast(err.message); }
}
async function saveMemory() {
  try { await api('/api/memory', { content: document.getElementById('mem-text').value }); toast('秘书记忆已保存（旧版已备份）'); loadAll(); } catch (err) { toast(err.message); }
}
loadAll();
</script>
</body>
</html>
"""
