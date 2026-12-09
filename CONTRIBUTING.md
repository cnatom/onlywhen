# Contributing to OnlyWhen

Thank you for your interest in contributing! **OnlyWhen** is built around **deep modules, zero mandatory third-party core dependencies, and silence-first UX**.

## Development Setup

```bash
git clone https://github.com/cnatom/onlywhen.git && cd onlywhen
uv venv --python 3.13
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/ruff check onlywhen tests
.venv/bin/pytest -v
```

## Design Principles

1. **Stdlib-only core**: Do not add runtime dependencies to `[project].dependencies` in `pyproject.toml`. Optional integrations belong in `[project.optional-dependencies]` or third-party plugins.
2. **Explicit dependency injection**: Modules accept `Config`, `Store`, `ModelRunner`, `MailTransport`, and `CalendarProvider` — never global singletons.
3. **Strict prompt-injection isolation**: Untrusted inputs (emails, chats, RSS feeds) must never get raw shell tools or create OS scheduled tasks.
4. **Tests for every change**: Every PR should pass `ruff check onlywhen tests` and `pytest -v` with no network calls in unit tests.

## Writing a Third-Party Plugin

Implement `CollectorPlugin` (`onlywhen/plugins/base.py`) and expose it via `pyproject.toml`:

```toml
[project.entry-points."onlywhen.plugins"]
my_plugin = "my_pkg.plugin:MyPlugin"
```

Tom Cat automatically discovers installed entry points at startup.
