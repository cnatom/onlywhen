"""OnlyWhen Plugin SDK: manifest loading, scaffolding, strict validation, and publish helpers."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_MANIFEST_FIELDS = ("schema_version", "id", "name", "version", "description", "entry")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
FORBIDDEN_CORE_IMPORTS = (
    "onlywhen.mail.action_server",
    "onlywhen.server",
    "onlywhen.agent.judge",
    "onlywhen.cli",
)
SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
)
ABS_PATH_PATTERNS = (
    re.compile(r"/Users/[A-Za-z0-9._-]+/"),
    re.compile(r"C:\\\\Users\\\\[A-Za-z0-9._-]+\\\\"),
)


def normalize_plugin_id(raw: str) -> str:
    """Normalize a plugin name into lower-case hyphen-delimited id (<= 64 chars)."""
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (raw or "").strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    return s[:64]


def load_local_plugin(plugin_dir: Path) -> Any | None:
    """Dynamically load a directory-based OnlyWhen plugin declared by ``plugin.json``."""
    pdir = Path(plugin_dir).resolve()
    manifest_file = pdir / "plugin.json"
    if not manifest_file.is_file():
        return None
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    pid = str(manifest.get("id") or pdir.name).strip()
    entry = str(manifest.get("entry") or "plugin.py:Plugin").strip()
    if ":" not in entry:
        return None
    rel_mod, attr = entry.split(":", 1)
    mod_file = (pdir / rel_mod).resolve()
    if not mod_file.is_relative_to(pdir) or not mod_file.is_file():
        return None

    mod_name = f"onlywhen_user_plugin_{pid.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(mod_name, mod_file)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    target = getattr(module, attr, None)
    if target is None:
        return None
    inst = target() if callable(target) else target
    if not getattr(inst, "name", None):
        inst.name = pid
    if not getattr(inst, "label", None):
        inst.label = str(manifest.get("name") or pid)
    if not getattr(inst, "subtitle", None):
        inst.subtitle = str(manifest.get("description") or "")
    inst._plugin_dir = pdir
    inst._manifest = manifest
    if not hasattr(inst, "get_ui_dir") and manifest.get("ui"):
        ui_dir = (pdir / Path(str(manifest["ui"])).parent).resolve()
        inst.get_ui_dir = lambda _d=ui_dir: _d
    if not hasattr(inst, "get_skill_path") and manifest.get("skill"):
        skill_path = (pdir / str(manifest["skill"])).resolve()
        inst.get_skill_path = lambda _p=skill_path: _p
    return inst


def discover_user_plugins(plugins_dir: Path | None) -> list[Any]:
    """Discover all directory-based plugins installed under ``<home>/plugins/<id>/``."""
    if plugins_dir is None or not Path(plugins_dir).is_dir():
        return []
    found: list[Any] = []
    for child in sorted(Path(plugins_dir).iterdir()):
        if not child.is_dir() or not (child / "plugin.json").is_file():
            continue
        try:
            inst = load_local_plugin(child)
            if inst is not None:
                found.append(inst)
        except Exception:
            continue
    return found


def compute_dir_sha256(plugin_dir: Path) -> str:
    """Compute a deterministic SHA-256 digest of all source files in a plugin directory."""
    pdir = Path(plugin_dir).resolve()
    h = hashlib.sha256()
    ignore_dirs = {"__pycache__", ".git", ".venv", "node_modules"}
    for path in sorted(pdir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(pdir)
        if any(part in ignore_dirs for part in rel.parts) or path.suffix == ".pyc":
            continue
        h.update(rel.as_posix().encode("utf-8"))
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def validate_plugin_dir(plugin_dir: Path, *, strict: bool = False) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate an OnlyWhen plugin directory against the official plugin contract."""
    pdir = Path(plugin_dir).resolve()
    errors: list[str] = []
    manifest: dict[str, Any] = {}

    if not pdir.is_dir():
        return False, [f"目录不存在：{pdir}"], manifest

    mfile = pdir / "plugin.json"
    if not mfile.is_file():
        return False, ["缺少必填清单文件 plugin.json"], manifest

    try:
        manifest = json.loads(mfile.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, [f"plugin.json 解析失败：{exc}"], manifest

    if not isinstance(manifest, dict):
        return False, ["plugin.json 根节点必须是 JSON 对象"], {}

    for key in REQUIRED_MANIFEST_FIELDS:
        if not manifest.get(key):
            errors.append(f"plugin.json 缺少必填字段：{key}")

    pid = str(manifest.get("id") or "")
    if pid and not PLUGIN_ID_RE.match(pid):
        errors.append(f"plugin id 必须为小写字母/数字/连字符（<=64 字符）：{pid!r}")

    ver = str(manifest.get("version") or "")
    if ver and not SEMVER_RE.match(ver):
        errors.append(f"version 必须符合 SemVer（如 0.1.0）：{ver!r}")

    entry = str(manifest.get("entry") or "")
    if ":" not in entry:
        errors.append("entry 必须为 'plugin.py:Plugin' 格式")
    else:
        rel_mod = entry.split(":", 1)[0]
        if not (pdir / rel_mod).is_file():
            errors.append(f"入口文件不存在：{rel_mod}")

    ui_rel = str(manifest.get("ui") or "").strip()
    if ui_rel and not (pdir / ui_rel).is_file():
        errors.append(f"声明的 UI 文件不存在：{ui_rel}")

    skill_rel = str(manifest.get("skill") or "").strip()
    if skill_rel:
        sf = pdir / skill_rel
        if not sf.is_file():
            errors.append(f"声明的 Skill 文件不存在：{skill_rel}")
        else:
            stext = sf.read_text(encoding="utf-8", errors="replace")
            if not stext.lstrip().startswith("---"):
                errors.append("SKILL.md 缺少 YAML frontmatter（--- name / description ---）")

    # Static source checks: no core coupling, no leaked secrets / local absolute paths
    for py_file in sorted(pdir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        src = py_file.read_text(encoding="utf-8", errors="replace")
        for forbidden in FORBIDDEN_CORE_IMPORTS:
            if forbidden in src:
                errors.append(f"{py_file.name} 禁止耦合核心私有模块：{forbidden}")
        if strict:
            for pat in SECRET_PATTERNS:
                if pat.search(src):
                    errors.append(f"{py_file.name} 疑似包含硬编码密钥")
            for pat in ABS_PATH_PATTERNS:
                if pat.search(src):
                    errors.append(f"{py_file.name} 包含本机绝对路径，禁止发布")

    # Static UI checks: forbid blocking browser dialogs (broken in Tauri WKWebView iframes)
    forbidden_ui_re = re.compile(r"\b(?:window\.)?(?:confirm|alert|prompt)\s*\(")
    for ui_file in sorted(pdir.rglob("*")):
        if not ui_file.is_file() or ui_file.suffix.lower() not in (".html", ".js", ".mjs"):
            continue
        ui_src = ui_file.read_text(encoding="utf-8", errors="replace")
        if forbidden_ui_re.search(ui_src):
            errors.append(
                f"{ui_file.relative_to(pdir)} 禁止使用 window.confirm/alert/prompt（Tauri WKWebView 静默拦截），请改用内联二次确认"
            )

    if strict:
        for extra in ("author", "permissions", "capabilities"):
            if not manifest.get(extra):
                errors.append(f"发布模式（--strict）要求 plugin.json 声明 {extra}")

    # Dynamic load & contract check
    if not errors:
        try:
            inst = load_local_plugin(pdir)
            if inst is None:
                errors.append("无法加载插件入口实例")
            else:
                for required_attr in ("name", "is_enabled", "collect", "render", "on_uninstall"):
                    if not hasattr(inst, required_attr):
                        errors.append(f"插件实例缺少协议方法/属性：{required_attr}")
        except Exception as exc:
            errors.append(f"插件动态加载失败：{type(exc).__name__}: {exc}")

    return len(errors) == 0, errors, manifest


def build_publish_info(plugin_dir: Path, *, repo: str = "", tag: str = "") -> dict[str, Any]:
    """Generate a marketplace.json PR entry with deterministic sha256 checksum."""
    ok, errors, manifest = validate_plugin_dir(plugin_dir, strict=True)
    if not ok:
        raise ValueError("严格校验未通过：\n- " + "\n- ".join(errors))
    ver = str(manifest["version"])
    return {
        "id": manifest["id"],
        "name": manifest["name"],
        "tagline": manifest["description"],
        "version": ver,
        "min_onlywhen_version": manifest.get("min_onlywhen_version", "0.2.0"),
        "author": manifest.get("author", ""),
        "tier": "verified",
        "capabilities": manifest.get("capabilities", ["input"]),
        "permissions": manifest.get("permissions", []),
        "source": {
            "repo": repo or manifest.get("homepage", ""),
            "tag": tag or f"v{ver}",
            "sha256": compute_dir_sha256(plugin_dir),
        },
    }


def scaffold_plugin(plugin_id: str, parent_dir: Path, *, display_name: str = "") -> Path:
    """Scaffold a standards-compliant OnlyWhen plugin directory."""
    pid = normalize_plugin_id(plugin_id)
    if not pid or not PLUGIN_ID_RE.match(pid):
        raise ValueError(f"无效的插件 ID：{plugin_id!r}")
    label = display_name.strip() or pid.replace("-", " ").title()
    target = Path(parent_dir).expanduser().resolve() / pid
    if target.exists():
        raise FileExistsError(f"目标目录已存在：{target}")

    (target / "ui").mkdir(parents=True, exist_ok=True)

    manifest = {
        "schema_version": 1,
        "id": pid,
        "name": label,
        "version": "0.1.0",
        "min_onlywhen_version": "0.2.0",
        "description": f"{label} 通道插件（只读监听，重要事项及时提醒）",
        "author": "your-github-handle",
        "homepage": f"https://github.com/your-github-handle/onlywhen-plugin-{pid}",
        "capabilities": ["input"],
        "permissions": ["events.ingest", "storage.plugin"],
        "entry": "plugin.py:Plugin",
        "ui": "ui/index.html",
        "skill": "SKILL.md",
    }
    (target / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    plugin_py = f'''"""OnlyWhen Plugin: {label}."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any


class Plugin:
    name = "{pid}"
    label = "{label}"
    subtitle = "{manifest["description"]}"
    tier = "COMMUNITY"
    directions = ("INPUT",)
    config_mode = "prompt"
    deterministic_kinds = frozenset({{"{pid}"}})

    def get_ui_dir(self) -> Path:
        return Path(__file__).resolve().parent / "ui"

    def get_skill_path(self) -> Path:
        return Path(__file__).resolve().parent / "SKILL.md"

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", True))

    def collect(self, store: Any, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        del store, now, plugin_cfg
        return 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        del events
        return None

    def on_event_ingest(self, payload: dict[str, Any], *, store: Any, now: float) -> bool:
        del payload, store, now
        return True

    def on_uninstall(self, store: Any) -> None:
        """Clean up plugin-owned keys in ``store`` when uninstalled."""
        del store

    def handle_api(self, action: str, method: str, body: dict[str, Any], ctx: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        del body
        store = ctx["store"]
        if action == "config" and method == "GET":
            return 200, {{
                "ok": True,
                "id": self.name,
                "label": self.label,
                "enabled": bool((store.get("input_switches") or {{}}).get(self.name, True)),
            }}
        return 404, {{"ok": False, "error": f"unknown action: {{action}}"}}

    def register_cli(self, subparsers: Any) -> None:
        p_doc = subparsers.add_parser("doctor", help="Check {label} plugin environment")
        p_doc.set_defaults(plugin_handler=self._cli_doctor)

    def _cli_doctor(self, args: Any, ctx: dict[str, Any]) -> int:
        del args
        print(json.dumps({{"ok": True, "plugin": self.name, "home": str(ctx["home"])}}, ensure_ascii=False))
        return 0
'''
    (target / "plugin.py").write_text(plugin_py, encoding="utf-8")

    ui_html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{label}</title>
  <style>
    :root {{ color-scheme: light dark; --bg: #fff; --muted: #71717a; --ink: #18181b; --border: rgba(24,24,27,0.08); }}
    :root[data-theme="dark"] {{ color-scheme: dark; --bg: #141416; --muted: #a1a1aa; --ink: #f4f4f5; --border: rgba(255,255,255,0.08); }}
    body {{ margin: 0; padding: 26px 32px; background: var(--bg); color: var(--ink); font: 13px/1.5 -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
    h1 {{ font-size: 20px; font-weight: 600; margin: 0 0 6px; }}
    p {{ color: var(--muted); margin: 0; }}
  </style>
</head>
<body>
  <h1>{label}</h1>
  <p>{manifest["description"]}</p>
  <script>
    const t = localStorage.getItem("onlywhen:theme");
    if (t === "dark" || t === "light") document.documentElement.dataset.theme = t;
    window.addEventListener("storage", (e) => {{
      if (e.key === "onlywhen:theme" && (e.newValue === "dark" || e.newValue === "light")) {{
        document.documentElement.dataset.theme = e.newValue;
      }}
    }});
  </script>
</body>
</html>
'''
    (target / "ui" / "index.html").write_text(ui_html, encoding="utf-8")

    skill_md = f'''---
name: onlywhen-plugin-{pid}
description: 使用固定步骤将 {label} 接入 OnlyWhen。
---

# {label} 接入指南

## 步骤 1：检查环境
运行确定性诊断命令：
```bash
owhen plugin {pid} doctor
```

## 步骤 2：完成接入并验收
按诊断输出完成接入配置，并在 OnlyWhen 桌面端「通道 → {label}」确认状态正常。
'''
    (target / "SKILL.md").write_text(skill_md, encoding="utf-8")

    return target
