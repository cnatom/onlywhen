/** Plugin Marketplace view: catalog grid, search/category filters, plugin details, install/uninstall. */

import { api, toast } from "../core/api";
import { esc, withButtonLoading } from "../core/dom";
import { copyText } from "../core/platform";
import { appState, reloadAll } from "../core/state";
import type { MarketplacePlugin } from "../core/types";

export async function renderMarketplace(
  detail: HTMLElement,
  onSelectChannel: (channelId: string) => void,
  guard?: { renderGen: number; epoch: number }
): Promise<void> {
  const isStale = () =>
    Boolean(guard && (guard.renderGen !== appState.channelRenderGen || guard.epoch !== appState.deviceEpoch));
  if (!appState.marketplaceCache) {
    detail.innerHTML = `<div class="detail-page"><div class="detail-sub">正在加载插件市场…</div></div>`;
    try {
      const res = await api<{ ok: boolean; plugins?: MarketplacePlugin[] }>("/api/plugins/marketplace");
      if (isStale()) return;
      appState.marketplaceCache = res.plugins || [];
    } catch (e: any) {
      if (isStale()) return;
      detail.innerHTML = `<div class="detail-page"><div class="empty">加载插件市场失败：${esc(e.message)}</div></div>`;
      return;
    }
  }
  if (isStale()) return;

  const list = appState.marketplaceCache || [];

  if (appState.selectedMarketPluginId) {
    const p = list.find((x) => x.id === appState.selectedMarketPluginId);
    if (!p) {
      appState.selectedMarketPluginId = "";
      renderMarketplace(detail, onSelectChannel);
      return;
    }
    const feats = (p.features || []).map((f) => `<li>${esc(f)}</li>`).join("");
    detail.innerHTML = `
      <div class="detail-page">
        <button class="mkt-back" id="mkt-btn-back" type="button">← 返回插件市场</button>
        <div class="detail-head">
          <div>
            <div class="detail-title">${esc(p.name)}</div>
            <div class="detail-sub">${esc(p.tagline)} · v${esc(p.version)} · ${esc(p.author)}</div>
          </div>
          <div class="kv-right">
            ${
              p.installed
                ? `${
                    p.uninstallable !== false
                      ? `<button class="btn danger" id="mkt-btn-do-uninstall" type="button">卸载</button>`
                      : ""
                  }<button class="btn primary" id="mkt-btn-open-installed" type="button">打开配置</button>`
                : `<button class="btn primary" id="mkt-btn-do-install" type="button">安装</button>`
            }
          </div>
        </div>
        <div class="detail-sec" style="margin-top:0;">
          <div class="detail-sec-head">插件简介</div>
          <div class="kv-row">
            <div class="kv-desc" style="font-size:13px;color:var(--ink-2);line-height:1.65;">${esc(p.description)}</div>
          </div>
        </div>
        ${
          feats
            ? `<div class="detail-sec">
                <div class="detail-sec-head">核心能力</div>
                <ul class="mkt-feat-list">${feats}</ul>
              </div>`
            : ""
        }
        <div class="detail-sec">
          <div class="detail-sec-head">数据与隐私</div>
          <div class="kv-row">
            <div class="kv-desc" style="font-size:12.5px;">${esc(p.privacy || "数据仅在你的个人设备间处理。")}</div>
          </div>
        </div>
      </div>
    `;
    document.getElementById("mkt-btn-back")?.addEventListener("click", () => {
      appState.selectedMarketPluginId = "";
      renderMarketplace(detail, onSelectChannel);
    });
    document.getElementById("mkt-btn-open-installed")?.addEventListener("click", () => {
      appState.selectedMarketPluginId = "";
      onSelectChannel(p.id);
    });
    document.getElementById("mkt-btn-do-install")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      try {
        await withButtonLoading(btn, "安装中…", async () => {
          const res = await api("/api/plugins/marketplace/install", { id: p.id });
          p.installed = true;
          toast(res.message || `已安装「${p.name}」`);
          appState.marketplaceCache = null;
          await reloadAll();
          appState.selectedMarketPluginId = "";
          onSelectChannel(p.id);
        });
      } catch (e: any) {
        toast(e.message);
      }
    });
    document.getElementById("mkt-btn-do-uninstall")?.addEventListener("click", async (ev) => {
      if (!window.confirm(`确定卸载「${p.name}」？已接入的账号配置也将一并移除。`)) return;
      const btn = ev.currentTarget as HTMLButtonElement;
      try {
        await withButtonLoading(btn, "卸载中…", async () => {
          const res = await api("/api/plugins/marketplace/uninstall", { id: p.id });
          p.installed = false;
          toast(res.message || `已卸载「${p.name}」`);
          appState.marketplaceCache = null;
          if (appState.activeChannelId === p.id) appState.activeChannelId = "email";
          await reloadAll();
          renderMarketplace(detail, onSelectChannel);
        });
      } catch (e: any) {
        toast(e.message);
      }
    });
    return;
  }

  const cats = ["全部", "即时通讯", "邮件与效率"];
  const q = appState.marketplaceQuery.trim().toLowerCase();
  const filtered = list.filter((p) => {
    if (appState.marketplaceCat !== "全部" && p.category !== appState.marketplaceCat) return false;
    if (q && !`${p.name} ${p.tagline} ${p.description} ${p.id}`.toLowerCase().includes(q)) return false;
    return true;
  });

  const catHtml = cats
    .map(
      (c) =>
        `<button class="mode-opt ${appState.marketplaceCat === c ? "active" : ""}" data-mkt-cat="${esc(c)}" type="button">${esc(c)}</button>`
    )
    .join("");

  const cardsHtml = filtered.length
    ? filtered
        .map(
          (p) => `
        <div class="mkt-card" data-mkt-open="${esc(p.id)}">
          <div class="mkt-card-top">
            <div>
              <div class="mkt-card-name">${esc(p.name)}</div>
              <div class="mkt-card-tag">${esc(p.tagline)}</div>
            </div>
            ${
              p.installed
                ? `<div style="display:flex;align-items:center;gap:6px;">
                    <span class="tag ok">已安装</span>
                    ${
                      p.uninstallable !== false
                        ? `<button class="btn sm danger" data-mkt-uninstall="${esc(p.id)}" type="button">卸载</button>`
                        : ""
                    }
                  </div>`
                : `<button class="btn sm primary" data-mkt-install="${esc(p.id)}" type="button">安装</button>`
            }
          </div>
          <div class="mkt-card-foot">
            <span>${esc(p.author)} · v${esc(p.version)}</span>
            <span>查看详情 →</span>
          </div>
        </div>`
        )
        .join("")
    : `<div class="empty">没有匹配的插件</div>`;

  detail.innerHTML = `
    <div class="detail-page">
      <div class="detail-head" style="margin-bottom:16px;">
        <div>
          <div class="detail-title">插件市场</div>
          <div class="detail-sub">为 OnlyWhen 扩展更多消息通道</div>
        </div>
      </div>

      ${
        list.length > 4
          ? `<div class="mkt-toolbar">
              <input class="mkt-search" id="mkt-search-in" value="${esc(appState.marketplaceQuery)}" placeholder="搜索插件名称或功能…">
              <div class="mode-seg">${catHtml}</div>
            </div>`
          : ""
      }

      <div class="mkt-grid" id="mkt-grid-slot">${cardsHtml}</div>

      <details style="margin-top:24px;">
        <summary style="font-size:12px;color:var(--muted);cursor:pointer;user-select:none;">从 GitHub 或本地安装 / 创建自定义插件</summary>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <input class="field-in" id="mkt-custom-pkg" placeholder="粘贴 github:owner/repo 或本地插件目录路径">
          <button class="btn" id="mkt-btn-custom-install" type="button">安装</button>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:12px;padding-top:12px;border-top:1px solid var(--border);">
          <span style="font-size:12px;color:var(--muted);">想按统一规范开发自己的通道插件？交给 AI 助手按官方契约生成。</span>
          <button class="btn sm" id="mkt-btn-create-plugin" type="button">复制创建指令</button>
        </div>
      </details>
    </div>
  `;

  const bindGridEvents = (root: HTMLElement) => {
    root.querySelectorAll<HTMLElement>("[data-mkt-open]").forEach((card) =>
      card.addEventListener("click", (e) => {
        if ((e.target as HTMLElement).closest("[data-mkt-install], [data-mkt-uninstall]")) return;
        appState.selectedMarketPluginId = card.dataset.mktOpen || "";
        renderMarketplace(detail, onSelectChannel, guard);
      })
    );
    root.querySelectorAll<HTMLButtonElement>("[data-mkt-uninstall]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.mktUninstall || "";
        if (!window.confirm("确定卸载该插件？已接入的账号配置也将一并移除。")) return;
        try {
          await withButtonLoading(btn, "卸载中…", async () => {
            const res = await api("/api/plugins/marketplace/uninstall", { id: pid });
            toast(res.message || "已卸载插件");
            appState.marketplaceCache = null;
            if (appState.activeChannelId === pid) appState.activeChannelId = "email";
            await reloadAll();
            if (!isStale()) renderMarketplace(detail, onSelectChannel, guard);
          });
        } catch (e: any) {
          toast(e.message);
        }
      })
    );
    root.querySelectorAll<HTMLButtonElement>("[data-mkt-install]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const pid = btn.dataset.mktInstall || "";
        try {
          await withButtonLoading(btn, "安装中…", async () => {
            const res = await api("/api/plugins/marketplace/install", { id: pid });
            toast(res.message || "安装成功");
            appState.marketplaceCache = null;
            await reloadAll();
            if (!isStale()) renderMarketplace(detail, onSelectChannel, guard);
          });
        } catch (e: any) {
          toast(e.message);
        }
      })
    );
  };

  const renderCardsOnly = () => {
    const slot = document.getElementById("mkt-grid-slot");
    if (!slot) return;
    const qq = appState.marketplaceQuery.trim().toLowerCase();
    const flt = list.filter((p) => {
      if (appState.marketplaceCat !== "全部" && p.category !== appState.marketplaceCat) return false;
      if (qq && !`${p.name} ${p.tagline} ${p.description} ${p.id}`.toLowerCase().includes(qq)) return false;
      return true;
    });
    slot.innerHTML = flt.length
      ? flt
          .map(
            (p) => `
        <div class="mkt-card" data-mkt-open="${esc(p.id)}">
          <div class="mkt-card-top">
            <div>
              <div class="mkt-card-name">${esc(p.name)}</div>
              <div class="mkt-card-tag">${esc(p.tagline)}</div>
            </div>
            ${
              p.installed
                ? `<div style="display:flex;align-items:center;gap:6px;">
                    <span class="tag ok">已安装</span>
                    ${
                      p.uninstallable !== false
                        ? `<button class="btn sm danger" data-mkt-uninstall="${esc(p.id)}" type="button">卸载</button>`
                        : ""
                    }
                  </div>`
                : `<button class="btn sm primary" data-mkt-install="${esc(p.id)}" type="button">安装</button>`
            }
          </div>
          <div class="mkt-card-foot">
            <span>${esc(p.author)} · v${esc(p.version)}</span>
            <span>查看详情 →</span>
          </div>
        </div>`
          )
          .join("")
      : `<div class="empty">没有匹配的插件</div>`;
    bindGridEvents(slot);
  };

  document.getElementById("mkt-search-in")?.addEventListener("input", (e) => {
    appState.marketplaceQuery = (e.target as HTMLInputElement).value;
    renderCardsOnly();
  });
  detail.querySelectorAll<HTMLButtonElement>("[data-mkt-cat]").forEach((b) =>
    b.addEventListener("click", () => {
      appState.marketplaceCat = b.dataset.mktCat || "全部";
      detail.querySelectorAll<HTMLButtonElement>("[data-mkt-cat]").forEach((x) =>
        x.classList.toggle("active", x.dataset.mktCat === appState.marketplaceCat)
      );
      renderCardsOnly();
    })
  );
  bindGridEvents(detail);
  document.getElementById("mkt-btn-create-plugin")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const prompt =
      "请阅读 https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/plugin-creator/SKILL.md ，帮我按 OnlyWhen 插件规范创建一个新插件。";
    await copyText(prompt);
    const orig = btn.textContent || "复制创建指令";
    btn.textContent = "已复制";
    toast("已复制插件创建指令，粘贴给你的 AI 助手即可");
    setTimeout(() => {
      btn.textContent = orig;
    }, 1800);
  });
  document.getElementById("mkt-btn-custom-install")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    const pkg = (document.getElementById("mkt-custom-pkg") as HTMLInputElement).value.trim();
    if (!pkg) {
      toast("请输入包名或 Git 地址");
      return;
    }
    try {
      await withButtonLoading(
        btn,
        "安装中…",
        async () => {
          const res = await api("/api/plugins/marketplace/install", { package: pkg });
          toast(res.message || "安装成功");
          appState.marketplaceCache = null;
          await reloadAll();
        },
        { restoreOnSuccess: true }
      );
    } catch (e: any) {
      toast(e.message);
    }
  });
}
