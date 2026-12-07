---
name: onlywhen-remote-core
description: Deploy OnlyWhen Core on a remote machine or Linux server, or deploy a self-hosted free Cloudflare Worker E2EE relay so any desktop/mobile client can connect without a public IP.
---

# OnlyWhen 远程大脑与自建中继接入指南（Agent Skill）

当用户要求你帮他配置 OnlyWhen 的跨设备连接、外网无公网 IP 穿透，或在 Linux 服务器 / 另一台电脑上部署 OnlyWhen Core 时，请按以下流程自动完成。

## 步骤 1：判断用户场景

询问或根据当前环境判断属于哪一种场景：

### 场景 A：两台个人电脑跨外网互联（无公网 IP，推荐自建免费 Cloudflare E2EE 中继）
1. 克隆或定位 OnlyWhen 仓库中的 `relay/cloudflare-worker` 目录（或从 `https://github.com/cnatom/onlywhen` 拉取）。
2. 检查本机是否安装 Node.js 与 `wrangler`：
   ```bash
   cd relay/cloudflare-worker
   npx wrangler login
   npx wrangler deploy
   ```
3. 记录部署成功后生成的专属中继地址，例如：`https://onlywhen-relay.<your-subdomain>.workers.dev`。
   - 所有流量均在客户端与 Core 之间端到端加密（AES-GCM / HMAC），中继仅转发密文，不存储明文。
4. 在作为 Core（后端大脑）的电脑上生成配对码：
   ```bash
   owhen link init --relay https://onlywhen-relay.<your-subdomain>.workers.dev
   ```
   或者直接调用本机 Core API：
   ```bash
   curl -X POST http://127.0.0.1:18790/api/link/init \
     -H "Content-Type: application/json" \
     -d '{"relay_url":"https://onlywhen-relay.<your-subdomain>.workers.dev"}'
   ```
5. 把返回的 `onlywhen://link?...` 配对码交给用户，让用户在另一台电脑的 OnlyWhen「设置 → 连接 → 连接其他设备」里粘贴即可。

### 场景 B：把 OnlyWhen Core 部署到 Linux 服务器 / VPS（24×7 在线）
1. 通过 SSH 登录用户的 Linux 服务器，创建独立虚拟环境并安装 OnlyWhen：
   ```bash
   python3 -m venv ~/.onlywhen-venv
   ~/.onlywhen-venv/bin/pip install git+https://github.com/cnatom/onlywhen.git
   ```
2. 在服务器上确认至少安装并登录了一个本地 CLI 引擎（如 `hermes` / `codex` / `opencode` / `claude` / `gemini`）。
3. 配置 `systemd` 用户服务保持 `owhen action-server` 24×7 运行（默认监听 `127.0.0.1:18790`）。
4. 连接方式二选一：
   - **SSH 隧道（最安全，免开端口）**：在客户端电脑运行 `ssh -fN -L 18790:127.0.0.1:18790 <user>@<server>`，客户端直连 `http://127.0.0.1:18790`。
   - **HTTPS 反向代理（适合手机与多端直连）**：用 Caddy / Nginx 反向代理到 `127.0.0.1:18790`，并设置 `ONLYWHEN_API_TOKEN` 鉴权密钥；把 `https://<your-domain>` 和 Token 交给用户在「设置 → 连接 → 服务器直连」填入。
5. 如果用户仍需接入微信：微信插件运行在**装有微信的个人 Mac / Windows 上**，只需把微信采集脚本的目标地址指向该 Core（或通过中继），Linux 服务器本身无需安装微信。

### 场景 C：同一局域网 / Tailscale 内网直连（零中继）
1. 在 Core 电脑上启动 `owhen action-server --host 0.0.0.0 --port 18790`（或绑定 Tailscale IP）。
2. 客户端在「设置 → 连接 → 服务器直连」直接填入 `http://<core-lan-or-tailscale-ip>:18790` 即可零延迟直连。

## 完成标准
- 向用户明确汇报：Core 运行在哪台机器、采用了哪种连接方式、以及可直接粘贴进 OnlyWhen App 的配对码或直连地址。
