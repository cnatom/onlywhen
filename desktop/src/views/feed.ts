/** Signal Feed view: Pet Chat, Active Signals & Loops, Silent Log, All, and Archived. */

import { api, toast } from "../core/api";
import { esc, withButtonLoading } from "../core/dom";
import { appState, reloadAll } from "../core/state";
import type { OverviewResponse } from "../core/types";
import { mergePetMessages, renderPetChat } from "./pet_chat";

export function renderFeed(overview: OverviewResponse): void {
  const loops = overview.loops || [];
  const closedLoops = overview.closed_loops || [];
  const decisions = overview.decisions || [];
  const spoken = decisions.filter((d) => d.decision === "speak" || d.decision === "interrupt");
  const spokenActive = spoken.filter((d) => !d.acknowledged);
  const spokenAck = spoken.filter((d) => d.acknowledged);
  const silent = decisions.filter((d) => d.decision === "silent");

  const activeCount = loops.length + spokenActive.length;
  const doneCount = closedLoops.length + spokenAck.length;
  document.getElementById("badge-feed")!.textContent = String(activeCount);
  document.getElementById("cnt-active")!.textContent = String(activeCount);
  document.getElementById("cnt-silent")!.textContent = String(silent.length);
  document.getElementById("cnt-all")!.textContent = String(loops.length + decisions.length);
  const cntDoneEl = document.getElementById("cnt-done");
  if (cntDoneEl) cntDoneEl.textContent = String(doneCount);

  if (Array.isArray(overview.pet_messages)) {
    mergePetMessages(overview.pet_messages);
  }

  if (appState.activeFeedNav === "chat") {
    renderPetChat(false);
    return;
  }

  const rows: string[] = [];
  if (appState.activeFeedNav === "done") {
    for (const l of closedLoops) {
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag ok">已完成待办</span>
              <span class="sig-title">${esc(l.what)}</span>
            </div>
            <div class="sig-desc">${esc(l.who || "我")}${l.due ? ` · 截止 ${esc(l.due)}` : ""}</div>
            <div class="sig-detail-meta">来源：${esc(l.source || "待办")} · 标识：${esc(l.id)}</div>
          </div>
          <div class="sig-acts">
            <button class="btn sm" data-reopen-loop="${esc(l.id)}">恢复</button>
            <button class="btn sm danger" data-del-loop="${esc(l.id)}">彻底删除</button>
          </div>
        </div>`);
    }
    for (const d of spokenAck) {
      const subj = d.message_subject || "重要提醒";
      rows.push(`
        <div class="sig-row">
          <div class="sig-main">
            <div class="sig-head">
              <span class="tag">已读信号</span>
              <span class="sig-title">${esc(subj)}</span>
            </div>
            <div class="sig-desc">${esc(d.reason || "")}</div>
            <div class="sig-detail-meta">类型：${esc(d.trigger_kind || "signal")}${d.ts_iso ? ` · 时间：${esc(d.ts_iso)}` : ""}</div>
          </div>
          <div class="sig-acts">
            <button class="btn sm" data-unack-id="${esc(d.id)}">恢复</button>
            <button class="btn sm danger" data-del-dec="${esc(d.id)}">彻底删除</button>
          </div>
        </div>`);
    }
  } else {
    if (appState.activeFeedNav === "active" || appState.activeFeedNav === "all") {
      for (const l of loops) {
        rows.push(`
          <div class="sig-row">
            <div class="sig-main">
              <div class="sig-head">
                <span class="tag blue">待办</span>
                <span class="sig-title">${esc(l.what)}</span>
              </div>
              <div class="sig-desc">${esc(l.who || "我")}${l.due ? ` · 截止 ${esc(l.due)}` : ""}</div>
              <div class="sig-detail-meta">负责人：${esc(l.who || "我")}${l.due ? ` · 截止：${esc(l.due)}` : ""} · 来源：${esc(l.source || "系统提取")}</div>
            </div>
            <div class="sig-acts">
              <button class="btn sm primary" data-close-loop="${esc(l.id)}">完成</button>
              <button class="btn sm" data-snooze-loop="${esc(l.id)}">明天</button>
            </div>
          </div>`);
      }
      const formatKind = (k: string) => {
        const s = String(k || "").toLowerCase();
        if (s === "email" || s === "mail") return "邮件";
        if (s === "wechat" || s === "wx") return "微信";
        if (s === "timer" || s === "reminder") return "定时提醒";
        return s || "消息";
      };
      const formatTs = (iso: string) => {
        if (!iso) return "";
        const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/);
        if (!m) return iso;
        const now = new Date();
        const isToday =
          now.getFullYear() === Number(m[1]) &&
          now.getMonth() + 1 === Number(m[2]) &&
          now.getDate() === Number(m[3]);
        return isToday ? `今天 ${m[4]}` : `${m[2]}-${m[3]} ${m[4]}`;
      };
      const listToShow = appState.activeFeedNav === "active" ? spokenActive : spoken;
      for (const d of listToShow) {
        const isAck = Boolean(d.acknowledged);
        const subj = d.message_subject || "重要提醒";
        const kindLabel = formatKind(d.trigger_kind || "");
        const timeLabel = formatTs(d.ts_iso || "");
        rows.push(`
          <div class="sig-row">
            <div class="sig-main">
              <div class="sig-head">
                <span class="tag ${isAck ? "" : "ok"}">${esc(kindLabel)}</span>
                ${isAck ? `<span class="tag">已读</span>` : ""}
                <span class="sig-title">${esc(subj)}</span>
              </div>
              <div class="sig-desc">${esc(d.reason || "")}</div>
              <div class="sig-detail-meta">${esc([kindLabel, timeLabel].filter(Boolean).join(" · "))}</div>
            </div>
            ${
              isAck
                ? ""
                : `<div class="sig-acts">
              <button class="btn sm" data-ack-id="${esc(d.id)}">已读</button>
              <button class="btn sm" data-toloop-id="${esc(d.id)}" data-toloop-what="${esc(subj)}" data-toloop-who="${esc(kindLabel)}">转待办</button>
            </div>`
            }
          </div>`);
      }
    }
    if (appState.activeFeedNav === "silent" || appState.activeFeedNav === "all") {
      const formatKindS = (k: string) => (k === "email" ? "邮件" : k === "wechat" ? "微信" : k || "消息");
      const formatTsS = (iso: string) => {
        const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})/);
        return m ? `${m[2]}-${m[3]} ${m[4]}` : iso || "";
      };
      for (const d of silent) {
        rows.push(`
          <div class="sig-row">
            <div class="sig-main">
              <div class="sig-head">
                <span class="tag">已静默</span>
                <span class="sig-title">${esc(d.message_subject || formatKindS(d.trigger_kind || ""))}</span>
              </div>
              <div class="sig-desc">${esc(d.reason || "已忽略，无需处理")}</div>
              <div class="sig-detail-meta">${esc([formatKindS(d.trigger_kind || ""), formatTsS(d.ts_iso || "")].filter(Boolean).join(" · "))}</div>
            </div>
          </div>`);
      }
    }
  }

  const titleMap: Record<string, string> = {
    active: "待处理信号与待办",
    silent: "已静默记录",
    all: "全部信号记录",
    done: "已归档",
  };
  const subMap: Record<string, string> = {
    active: activeCount > 0 ? `${activeCount} 条待处理` : "当前没有待处理事项",
    silent: `${silent.length} 条已静默消息`,
    all: `共 ${loops.length + decisions.length} 条记录`,
    done: "已完成和已忽略的事项保存在这里，可随时恢复",
  };
  const detail = document.getElementById("feed-detail")!;
  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head" style="margin-bottom:14px;">
        <div>
          <div class="detail-title">${titleMap[appState.activeFeedNav] || "信号"}</div>
          <div class="detail-sub">${subMap[appState.activeFeedNav] || ""}</div>
        </div>
      </div>
      <div class="list-grid" id="feed-list">${rows.length ? rows.join("") : `<div class="empty">当前分类下暂无记录</div>`}</div>
    </div>
  `;

  const el = document.getElementById("feed-list")!;
  el.querySelectorAll<HTMLElement>(".sig-row").forEach((row) =>
    row.addEventListener("click", (e) => {
      if ((e.target as HTMLElement).closest(".sig-acts")) return;
      row.classList.toggle("expanded");
    })
  );

  el.querySelectorAll<HTMLButtonElement>("[data-reopen-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.reopenLoop!;
      if (appState.cachedOverview) {
        const item = (appState.cachedOverview.closed_loops || []).find((x: any) => String(x.id) === id);
        appState.cachedOverview.closed_loops = (appState.cachedOverview.closed_loops || []).filter((x: any) => String(x.id) !== id);
        if (item) appState.cachedOverview.loops = [{ ...item, status: "open" }, ...(appState.cachedOverview.loops || [])];
        renderFeed(appState.cachedOverview);
      }
      toast("已恢复到待处理");
      try {
        await api("/api/loops/reopen", { id });
      } catch (e: any) {
        toast(e.message);
        reloadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-del-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (b.dataset.confirm !== "1") {
        b.dataset.confirm = "1";
        b.textContent = "确认删除？";
        return;
      }
      const id = b.dataset.delLoop!;
      if (appState.cachedOverview) {
        appState.cachedOverview.closed_loops = (appState.cachedOverview.closed_loops || []).filter((x: any) => String(x.id) !== id);
        renderFeed(appState.cachedOverview);
      }
      toast("已彻底删除");
      try {
        await api("/api/loops/delete", { id });
      } catch (e: any) {
        toast(e.message);
        reloadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-unack-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.unackId!;
      if (appState.cachedOverview) {
        for (const d of appState.cachedOverview.decisions || []) {
          if (String(d.id) === decId) d.acknowledged = false;
        }
        renderFeed(appState.cachedOverview);
      }
      toast("已恢复到待处理");
      try {
        await api("/api/decisions/unack", { decision_id: decId });
      } catch (e: any) {
        toast(e.message);
        reloadAll();
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-del-dec]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (b.dataset.confirm !== "1") {
        b.dataset.confirm = "1";
        b.textContent = "确认删除？";
        return;
      }
      const decId = b.dataset.delDec!;
      if (appState.cachedOverview) {
        appState.cachedOverview.decisions = (appState.cachedOverview.decisions || []).filter((x: any) => String(x.id) !== decId);
        renderFeed(appState.cachedOverview);
      }
      toast("已彻底删除");
      try {
        await api("/api/decisions/delete", { decision_id: decId });
      } catch (e: any) {
        toast(e.message);
        reloadAll();
      }
    })
  );

  el.querySelectorAll<HTMLButtonElement>("[data-close-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.closeLoop!;
      try {
        await withButtonLoading(b, "处理中…", async () => {
          await api("/api/loops/close", { id });
          toast("已归档");
          await reloadAll();
        });
      } catch (e: any) {
        toast(e.message);
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-snooze-loop]").forEach((b) =>
    b.addEventListener("click", async () => {
      const id = b.dataset.snoozeLoop!;
      try {
        await withButtonLoading(b, "处理中…", async () => {
          await api("/api/loops/snooze", { id, hours: 24 });
          toast("已延后至明天");
          await reloadAll();
        });
      } catch (e: any) {
        toast(e.message);
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-ack-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.ackId!;
      try {
        await withButtonLoading(b, "处理中…", async () => {
          await api("/api/decisions/ack", { decision_id: decId });
          toast("已忽略");
          await reloadAll();
        });
      } catch (e: any) {
        toast(e.message);
      }
    })
  );
  el.querySelectorAll<HTMLButtonElement>("[data-toloop-id]").forEach((b) =>
    b.addEventListener("click", async () => {
      const decId = b.dataset.toloopId!;
      const what = b.dataset.toloopWhat || "";
      const who = b.dataset.toloopWho || "";
      try {
        await withButtonLoading(b, "处理中…", async () => {
          await api("/api/decisions/to-loop", { decision_id: decId, what, who });
          toast("已转为待办");
          await reloadAll();
        });
      } catch (e: any) {
        toast(e.message);
      }
    })
  );
}
