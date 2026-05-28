# Sisense Plugin Manager

This repository is a convenient way to access the code from the Sisense Community article [Managing Sisense Plugin States via the REST API](https://community.sisense.com/forum/add-ons-plug-ins-28/topic/managing-sisense-plugin-states-via-the-rest-api-5363/). The article covers the background, use cases, and configuration in detail. This repository contains the code and a quick way to download the code.

A Python command line tool that enables and disables Sisense plugins via the REST API, using a simple configuration file as the source of truth.

Supports enabling and disabling plugins, isolating a single plugin for faster development builds, saving and restoring named snapshots of plugin state, and previewing changes before applying them. The tool does not install or uninstall plugins, and does not update or modify plugin code.

---

## Prerequisites

- Python 3.7 or later
- Network access to the Sisense instance (the tool runs remotely, no server access or SSH required)
- A Sisense API token: Admin > REST API > v1.0 > GET /authentication/tokens/api

---

## Setup

Install dependencies:

```
pip install -r requirements.txt
```

Copy the example config and fill in your instance URL and token:

```
cp config.yaml.example config.yaml
```

```yaml
sisense:
  url: https://your-sisense-instance.com
  token: YOUR_API_TOKEN_HERE
```

Add the plugins to enable to the `enable_plugins` list in `config.yaml`. See [Configuration](#configuration) for all available settings.

---

## Usage

Enable plugins in `enable_plugins`, disable plugins in `disable_plugins`, leave everything else unchanged:

```
python plugin_manager.py
```

Preview what would change without making any API calls:

```
python plugin_manager.py --dry-run
```

Restore the most recent snapshot:

```
python plugin_manager.py --restore-snapshot
```

---

## Common use cases

**Maintain a known good plugin baseline**

Keep `enable_plugins` in `config.yaml` up to date. Run the script after upgrades, support sessions, or any time the instance may have drifted from the expected state. To also disable any currently enabled plugin not in the list:

```
python plugin_manager.py --strict
```

**Test against a stock Sisense instance**

Clear `enable_plugins` in `config.yaml` and run with `--strict` to disable all plugins. The current state is saved automatically before any changes are made.

```
# with enable_plugins cleared in config.yaml
python plugin_manager.py --strict

# restore when done
python plugin_manager.py --restore-snapshot
```

**Develop and iterate on a single plugin**

With many plugins installed, Sisense rebuilds all of them on each change. `--enable-one` disables everything else and enables only the specified plugin, which significantly reduces rebuild time on instances with many plugins.

```
python plugin_manager.py --enable-one MyPlugin
```

---

## Snapshots

The script saves snapshots as YAML files to a `snapshots/` folder alongside the script. Snapshots capture the full enabled and disabled plugin state at a point in time.

Snapshots are saved automatically before any run that changes state. Named snapshots can also be saved and restored explicitly:

```
# save the current state with a specific name
python plugin_manager.py --save-snapshot before-upgrade

# list all saved snapshots
python plugin_manager.py --list-snapshots

# restore a specific snapshot
python plugin_manager.py --restore-snapshot before-upgrade
```

Use `--log-version` when saving a snapshot to also record the version of each plugin at that point in time.

---

## Configuration

```yaml
sisense:
  url: https://your-sisense-instance.com
  token: YOUR_API_TOKEN_HERE   # Admin → REST API → v1.0 → GET /authentication/tokens/api
  bulk: true  # set false to send one API call per plugin instead of a single batch request

# Plugins to enable.
# Accepts short names (SwitchDimension) or full names (plugin-SwitchDimension).
# Matching is case-insensitive.
#
# Default behavior:  enable listed plugins; leave every other plugin unchanged.
# With --strict:     also disable any currently-enabled plugin NOT in this list.
enable_plugins:
  - examplePlugin

# Plugins to explicitly disable (optional).
# Only needed without --strict, where unlisted plugins are left alone.
# disable_plugins:
#   - anotherExamplePlugin
```

**`enable_plugins`**: plugins to enable. Unlisted plugins are left unchanged by default. With `--strict`, any currently enabled plugin not on this list will be disabled.

**`disable_plugins`**: optional. Plugins to explicitly disable without using `--strict`.

**`bulk`**: send all changes in a single batch PATCH request (`true`, default) or one request per plugin (`false`). The per-plugin mode is slower but easier to diagnose partial failures.

---

## Plugin name matching

Plugin names accept either the short form (`SwitchDimension`) or the full form (`plugin-SwitchDimension`), in both `config.yaml` and CLI arguments. Matching is case-insensitive.

---

## Full option reference

```
usage: plugin_manager.py [-h] [--config FILE] [--dry-run] [--no-bulk]
                         [--skip-snapshot] [--log-version] [--strict]
                         [--enable-only | --disable-only]
                         [--enable-one PLUGIN | --save-snapshot [NAME] |
                         --list-snapshots | --restore-snapshot [NAME]]

options:
  -h, --help            show this help message and exit
  --config FILE         Path to config.yaml (default: config.yaml next to this script)
  --dry-run             Preview what would change; make no API calls and save no snapshot
  --no-bulk             Send one API call per plugin instead of a single batch PATCH.
                        Slower but easier to diagnose partial failures.
                        Overrides sisense.bulk in config.
  --skip-snapshot       Do not automatically save a snapshot before this run
  --log-version         Record each plugin's version in any snapshot saved this run
  --strict              Also disable every currently enabled plugin not in enable_plugins.
                        Always active for --restore-snapshot.
  --enable-only         Run only the enable step; skip all disables
  --disable-only        Run only the disable step; skip all enables
  --enable-one PLUGIN   Enable exactly one plugin and disable all currently enabled others
  --save-snapshot [NAME]
                        Save the current plugin state as a named snapshot.
                        Omit NAME for an auto-generated timestamp filename.
  --list-snapshots      List all saved snapshots with creation date and enabled plugin count
  --restore-snapshot [NAME]
                        Restore plugin state to match a saved snapshot.
                        Omit NAME to use the most recently created snapshot.
```
