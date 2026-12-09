# OnlyWhen Plugins

Every plugin declares whether it supports **`INPUT`**, **`OUTPUT`**, or both — and each direction has its own independent ON/OFF switch.

## Official & Supported Catalog

| Plugin | Directions | Tier | Description |
| :--- | :--- | :--- | :--- |
| **`email`** | `INPUT` `OUTPUT` | `OFFICIAL` | Incremental IMAP inbox/reply watcher (`INPUT`) and SMTP card delivery (`OUTPUT`). |
| **`wechat`** | `INPUT` `OUTPUT` | `3RD-PARTY` | Local bridge ingestion (`INPUT`) and external sender command (`OUTPUT`). OnlyWhen core contains zero proprietary decryption or reverse-engineering code. |

Built-in local **HTML Feed** (`/feed`) is part of OnlyWhen core and works out of the box with zero configuration.

## Installing Third-Party Plugins

```bash
owhen plugin list
owhen plugin install <package-or-git-url>
```

## Writing a Custom Input Plugin

Expose a `CollectorPlugin` subclass via the `onlywhen.plugins` entry-point group in your `pyproject.toml`:

```toml
[project.entry-points."onlywhen.plugins"]
my_source = "my_pkg.plugin:MySourcePlugin"
```

Implement `name`, `is_enabled(plugin_cfg)`, and `collect(store, now, plugin_cfg) -> int`.
