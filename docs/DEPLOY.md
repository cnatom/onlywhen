# 部署与常驻指南（Deploy）

Tom Cat 由 3 个轻量进程协作：
1. **核心心跳**（`tomcat run`）：每 5 分钟由 OS 定时任务拉起一次，执行采集、计时器、判断层、发信、回信和 Dream 整理。
2. **邮箱哨兵**（`tomcat watch`）：常驻监听收件箱新邮件与用户回信（单命令同时运行收件箱与回信哨兵）。
3. **按钮回调服务**（`tomcat action-server`）：本地 HTTP 服务，响应邮件里「已完成 / 延后 / 打开原文」一键按钮。

## Windows（任务计划程序）

```powershell
.\deploy\windows\install_tasks.ps1 -RepoPath "C:\Users\你的用户名\tomcat"
```

## macOS（launchd）

将 [deploy/macos/com.tomcat.run.plist](../deploy/macos/com.tomcat.run.plist) 中的 `/PATH/TO/TOMCAT` 替换为实际仓库路径，复制到 `~/Library/LaunchAgents/` 后执行：

```bash
launchctl load -w ~/Library/LaunchAgents/com.tomcat.run.plist
```

## Linux（systemd user timer）

将 [deploy/linux/tomcat-run.service](../deploy/linux/tomcat-run.service) 和 [deploy/linux/tomcat-run.timer](../deploy/linux/tomcat-run.timer) 中的路径替换后复制到 `~/.config/systemd/user/`：

```bash
systemctl --user daemon-reload
systemctl --user enable --now tomcat-run.timer
```

## 随 GitHub 仓库自动更新

```bash
# 仅检查远端是否有新提交与变更日志
tomcat update --check

# 拉取最新代码（--ff-only）并自动重装包与自检
tomcat update
```

也可在 `config/config.toml` 中开启定期检查（甚至自动快进更新）：

```toml
[update]
check_enabled = true
check_interval_hours = 24
auto_apply = false      # 改为 true 则每次发现上游更新时自动快进拉取并重装
```
