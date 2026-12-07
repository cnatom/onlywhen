"""Frozen single-binary entry point for the OnlyWhen Desktop sidecar engine."""

from __future__ import annotations

from tomcat.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
