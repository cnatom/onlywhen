"""Public facade for CLI engine discovery, version checks, installation, and auth.

Re-exports the deep internal modules (`versions`, `discovery`, `installer`, `auth`)
behind a single stable interface for callers and tests.
"""

from __future__ import annotations

import subprocess  # noqa: F401  # re-exported for test monkeypatching compatibility

from onlywhen.harness.auth import (
    _AUTH_SESSIONS,
    cancel_engine_device_auth,
    configure_engine_credentials,
    discover_engine_account,
    get_engine_device_auth_status,
    start_engine_device_auth,
)
from onlywhen.harness.discovery import (
    _MODEL_CACHE,
    VISION_HINTS,
    discover_cli_models,
    infer_model_vision,
    invalidate_model_cache,
)
from onlywhen.harness.installer import (
    _UPGRADE_JOBS,
    CLI_ENGINE_META,
    _run_npm_global_install,
    get_engine_upgrade_status,
    install_cli_engine,
    upgrade_cli_engine,
)
from onlywhen.harness.versions import (
    _NPM_LATEST_CACHE,
    NPM_PACKAGE_MAP,
    check_engine_update,
    decode_cli_output,
    fetch_latest_npm_version,
    find_best_cli_binary,
    format_semver,
    invalidate_npm_cache,
    parse_semver,
)

_decode_cli_output = decode_cli_output

__all__ = [
    "CLI_ENGINE_META",
    "NPM_PACKAGE_MAP",
    "VISION_HINTS",
    "_AUTH_SESSIONS",
    "_MODEL_CACHE",
    "_NPM_LATEST_CACHE",
    "_UPGRADE_JOBS",
    "_decode_cli_output",
    "_run_npm_global_install",
    "cancel_engine_device_auth",
    "check_engine_update",
    "configure_engine_credentials",
    "decode_cli_output",
    "discover_cli_models",
    "discover_engine_account",
    "fetch_latest_npm_version",
    "find_best_cli_binary",
    "format_semver",
    "get_engine_device_auth_status",
    "get_engine_upgrade_status",
    "infer_model_vision",
    "install_cli_engine",
    "invalidate_model_cache",
    "invalidate_npm_cache",
    "parse_semver",
    "start_engine_device_auth",
    "upgrade_cli_engine",
]
