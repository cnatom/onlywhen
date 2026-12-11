"""Frozen single-binary entry point for the OnlyWhen Desktop sidecar engine."""

from __future__ import annotations

from onlywhen.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
