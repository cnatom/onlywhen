"""Universal CLI real-time execution layer (provider-agnostic).

Guarantees responsive pet replies and companion whispers regardless of which CLI
agent the user connects (Hermes, Codex, OpenCode, Claude Code, Gemini, etc.):
  * Streaming delivery via ``on_delta`` callbacks so the UI renders tokens as they arrive.
  * Provider-agnostic local image handoff (writes data URIs to temporary image files).
  * Stale-request coalescing per key so rapid incoming chat bursts never queue up.
"""

from __future__ import annotations

import base64
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any


class StaleRequestTracker:
    """Tracks the latest request generation per channel key to drop stale whispers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._gens: dict[str, int] = {}

    def next_gen(self, key: str) -> int:
        with self._lock:
            val = self._gens.get(key, 0) + 1
            self._gens[key] = val
            return val

    def is_latest(self, key: str, gen: int) -> bool:
        with self._lock:
            return self._gens.get(key, 0) == gen


def materialize_images(images: list[str] | None) -> tuple[list[str], list[Path]]:
    """Convert data URIs to temporary image files for CLI agents; return (paths, temp_files_to_cleanup)."""
    if not images:
        return [], []
    paths: list[str] = []
    temps: list[Path] = []
    for item in images[:4]:
        s = str(item or "").strip()
        if not s:
            continue
        if s.startswith("data:image/"):
            try:
                head, b64 = s.split(",", 1)
                ext = "png"
                if "jpeg" in head or "jpg" in head:
                    ext = "jpg"
                elif "webp" in head:
                    ext = "webp"
                raw = base64.b64decode(b64)
                fd, tmp_name = tempfile.mkstemp(prefix="ow_img_", suffix=f".{ext}")
                p = Path(tmp_name)
                p.write_bytes(raw)
                try:
                    import os

                    os.close(fd)
                except OSError:
                    pass
                paths.append(str(p))
                temps.append(p)
            except Exception:
                continue
        elif Path(s).is_file():
            paths.append(s)
    return paths, temps


def run_harness_realtime(
    runner: Any,
    system_prompt: str,
    user_text: str,
    *,
    budget: int = 25,
    model: str | None = None,
    images: list[str] | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> str:
    """Invoke any HarnessAdapter with best-effort streaming and image handoff."""
    img_paths, temp_files = materialize_images(images)
    try:
        kwargs: dict[str, Any] = {"budget": budget, "model": model}
        if img_paths:
            kwargs["images"] = img_paths
        if on_delta is not None:
            kwargs["on_delta"] = on_delta
        try:
            return str(runner.run(system_prompt, user_text, **kwargs) or "").strip()
        except TypeError:
            # Backward-compatible fallback for adapters that don't accept images/on_delta
            kwargs.pop("on_delta", None)
            if img_paths:
                user_with_imgs = (
                    user_text
                    + "\n\n[Attached local images]\n"
                    + "\n".join(f"- {p}" for p in img_paths)
                )
            else:
                user_with_imgs = user_text
            kwargs.pop("images", None)
            out = str(runner.run(system_prompt, user_with_imgs, **kwargs) or "").strip()
            if on_delta and out:
                on_delta(out)
            return out
    finally:
        for tp in temp_files:
            try:
                tp.unlink(missing_ok=True)
            except OSError:
                pass
