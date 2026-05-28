#!/usr/bin/env python3
"""
test_plugin_manager.py: Integration test suite for plugin_manager.py.

Exercises every major CLI option against the live Sisense instance configured
in config.yaml.  Before any tests run, the current plugin state is captured as
a snapshot named 'test_initial'.  That snapshot is always restored at the end,
whether tests pass or fail, so the instance is left in the same state it was in
before the suite ran.

Usage:
    python test_plugin_manager.py
    python test_plugin_manager.py --verbose    # print full command output for each test
    python test_plugin_manager.py --keep       # keep test_*.yaml snapshot files after run
"""

import argparse
import io
import sys
import subprocess
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

SCRIPT_DIR        = Path(__file__).parent.parent
PLUGIN_MANAGER_PY = SCRIPT_DIR / "plugin_manager.py"

sys.path.insert(0, str(SCRIPT_DIR))
from plugin_manager import (
    DEFAULT_CONFIG_PATH,
    SNAPSHOTS_DIR,
    load_config,
    make_auth_headers,
    build_name_lookup,
    plugin_matches_lookup,
    _paginate_plugins,
    load_snapshot,
    _snapshot_enable_list,
)

# Suite state

VERBOSE       = False
_passed       = 0
_failed       = 0
_failure_list = []

# Plugin used for --enable-one tests; must be present in the instance.
SINGLE_PLUGIN_TARGET = "SwitchDimension"

# CLI runner

def cli(*args: str, expect_exit: int = 0, expect_in: tuple = (), expect_not_in: tuple = ()) -> tuple:
    """
    Run plugin_manager.py with the given arguments as a subprocess.

    Returns (passed: bool, output: str).  Never raises; failures are
    expressed as a False return value so tests can continue after a failure.
    """
    cmd  = [sys.executable, str(PLUGIN_MANAGER_PY)] + list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=SCRIPT_DIR)
    output = (proc.stdout + proc.stderr).strip()

    if VERBOSE:
        print(f"\n    $ python plugin_manager.py {' '.join(args)}")
        for line in output.splitlines():
            print(f"      {line}")

    if proc.returncode != expect_exit:
        return False, f"exit {proc.returncode} (expected {expect_exit}): {output[:300]}"
    for token in expect_in:
        if token not in output:
            return False, f"expected string not in output: {token!r}: {output[:300]}"
    for token in expect_not_in:
        if token in output:
            return False, f"unexpected string in output: {token!r}"
    return True, output

# Test recording

def record(name: str, passed: bool, reason: str = "") -> bool:
    global _passed, _failed
    if passed:
        print(f"  [PASS] {name}")
        _passed += 1
    else:
        print(f"  [FAIL] {name}")
        if reason:
            print(f"         {reason}")
        _failed += 1
        _failure_list.append(f"{name}: {reason}" if reason else name)
    return passed


def test(name: str, *args: str, **kwargs) -> bool:
    """Run a single CLI test and record the result."""
    passed, detail = cli(*args, **kwargs)
    return record(name, passed, detail if not passed else "")

# API state helpers (all output suppressed)

def _api_credentials():
    config  = load_config(DEFAULT_CONFIG_PATH)
    sisense = config.get("sisense", {})
    return sisense.get("url", "").rstrip("/"), make_auth_headers(sisense.get("token", ""))


def fetch_all_plugins_silent() -> list:
    """Fetch the full plugin list from the API without printing anything."""
    base_url, auth_headers = _api_credentials()
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stderr(buf):
        try:
            return _paginate_plugins(base_url, auth_headers)
        except Exception as exc:
            print(f"  ERROR fetching plugins: {exc}", file=sys.stderr)
            return []


def get_enabled_folders() -> set:
    """Return the set of currently enabled plugin folderNames from the API."""
    return {p["folderName"] for p in fetch_all_plugins_silent() if p.get("isEnabled")}

# State assertions

def assert_matches_snapshot(label: str, snapshot_name: str) -> bool:
    """Verify that the current API state matches the enable list in a snapshot."""
    expected = set(_snapshot_enable_list(load_snapshot(snapshot_name)))
    actual   = get_enabled_folders()
    missing  = expected - actual
    extra    = actual   - expected
    passed   = not missing and not extra
    reason   = ""
    if missing:
        reason += f"should be enabled but aren't: {sorted(missing)[:5]}"
    if extra:
        reason += ("  " if reason else "") + f"enabled but shouldn't be: {sorted(extra)[:5]}"
    return record(f"  state check: matches snapshot '{snapshot_name}'", passed, reason)


def assert_only_enabled(label: str, folder_name: str) -> bool:
    """Verify that exactly one plugin is currently enabled."""
    actual  = get_enabled_folders()
    passed  = actual == {folder_name}
    reason  = ""
    if folder_name not in actual:
        reason += f"{folder_name!r} is not enabled.  "
    extra = actual - {folder_name}
    if extra:
        reason += f"Also enabled (should be off): {sorted(extra)[:5]}"
    return record(f"  state check: only {folder_name!r} is enabled", passed, reason)


def assert_strict_config_state(label: str) -> bool:
    """
    Verify that after --strict, every currently enabled plugin matches the
    config's enable_plugins list.

    Uses plugin_matches_lookup() so plugins whose folderName differs from their
    config name are matched correctly through the API name field.
    """
    config        = load_config(DEFAULT_CONFIG_PATH)
    enable_names  = config.get("enable_plugins") or config.get("plugins", [])
    enable_lookup = build_name_lookup(enable_names)

    all_plugins     = fetch_all_plugins_silent()
    enabled_plugins = [p for p in all_plugins if p.get("isEnabled")]
    unlisted = [
        p["folderName"] for p in enabled_plugins
        if not plugin_matches_lookup(p, enable_lookup)
    ]
    passed = len(unlisted) == 0
    reason = f"Enabled but not in enable_plugins: {sorted(unlisted)[:5]}" if unlisted else ""
    return record("  state check: no unlisted plugins are enabled after --strict", passed, reason)

# Helpers

def snapshot_path(name: str) -> Path:
    return SNAPSHOTS_DIR / f"{name}.yaml"


def restore_to_initial(silent: bool = True) -> bool:
    """Restore the instance to the test_initial snapshot without counting as a test."""
    passed, output = cli("--restore-snapshot", "test_initial", "--skip-snapshot")
    if not passed and not silent:
        print(f"  WARNING: restore to test_initial failed: {output[:200]}")
    return passed


def cleanup_created_snapshots(snapshots_before_run: set):
    """Delete any snapshot files that did not exist before the test run started."""
    current = set(SNAPSHOTS_DIR.glob("*.yaml"))
    created = current - snapshots_before_run
    for path in created:
        path.unlink()
    if created:
        print(f"  Removed {len(created)} snapshot(s) created during the run.")

# Main

def main():
    global VERBOSE

    ap = argparse.ArgumentParser(description="Integration test suite for plugin_manager.py.")
    ap.add_argument("--verbose", "-v", action="store_true",
                    help="Print full command output for every test")
    ap.add_argument("--keep", action="store_true",
                    help="Keep test_*.yaml snapshot files after the run")
    args = ap.parse_args()
    VERBOSE = args.verbose

    print("=" * 62)
    print("plugin_manager.py - integration test suite")
    print("=" * 62)

    # Setup
    print("\n[Setup]")
    # snapshot set before the run; teardown removes only newly created ones
    snapshots_before_run = set(SNAPSHOTS_DIR.glob("*.yaml")) if SNAPSHOTS_DIR.exists() else set()

    passed, output = cli("--save-snapshot", "test_initial", "--skip-snapshot")
    if not passed:
        print(f"  ERROR: could not save initial snapshot, aborting.")
        print(f"  {output[:300]}")
        sys.exit(1)
    print("  Saved current state as snapshot 'test_initial'.")

    try:
        # Group 1: Dry-run and read-only (no state changes)
        print("\n[Group 1]  Dry-run & read-only (no state changes)")

        test("--list-snapshots",
             "--list-snapshots",
             expect_in=("test_initial",))

        test("--dry-run (default sync)",
             "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        test("--strict --dry-run",
             "--strict", "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        test("--enable-only --dry-run",
             "--enable-only", "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        test("--disable-only --dry-run",
             "--disable-only", "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        test(f"--enable-one {SINGLE_PLUGIN_TARGET} --dry-run",
             "--enable-one", SINGLE_PLUGIN_TARGET, "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        test("--restore-snapshot test_initial --dry-run",
             "--restore-snapshot", "test_initial", "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        test("--restore-snapshot (latest) --enable-only --dry-run",
             "--restore-snapshot", "--enable-only", "--dry-run", "--skip-snapshot",
             expect_in=("[DRY RUN]",))

        # Group 2: Snapshot management
        print("\n[Group 2]  Snapshot management")

        test("--save-snapshot test_manual",
             "--save-snapshot", "test_manual", "--skip-snapshot")
        record("test_manual.yaml was created on disk",
               snapshot_path("test_manual").exists())

        test("--save-snapshot test_versioned --log-version",
             "--save-snapshot", "test_versioned", "--log-version", "--skip-snapshot")
        has_versions = (
            snapshot_path("test_versioned").exists()
            and bool(load_snapshot("test_versioned").get("plugin_versions"))
        )
        record("test_versioned.yaml contains plugin_versions",
               has_versions,
               "plugin_versions key absent or empty" if not has_versions else "")

        test("--save-snapshot (auto-named)",
             "--save-snapshot", "--skip-snapshot")

        test("--list-snapshots shows newly created snapshots",
             "--list-snapshots",
             expect_in=("test_manual", "test_versioned"))

        test("--list-snapshots shows 'yes' in Versions column for test_versioned",
             "--list-snapshots",
             expect_in=("yes",))

        # Group 3: State-changing sync tests
        print("\n[Group 3]  State-changing sync tests")

        # 3a. Default sync
        restore_to_initial()
        test("Default sync",
             "--skip-snapshot")

        # 3b. Enable-only: enables listed plugins, disables nothing
        restore_to_initial()
        test("--enable-only sync",
             "--enable-only", "--skip-snapshot")

        # 3c. Strict sync: only config-listed plugins should remain enabled
        restore_to_initial()
        test("--strict sync",
             "--strict", "--skip-snapshot")
        assert_strict_config_state("--strict sync")

        # 3d. Disable-only: disable_plugins is empty in config, so nothing should change
        restore_to_initial()
        test("--disable-only (no disable_plugins configured → nothing to change)",
             "--disable-only", "--skip-snapshot",
             expect_in=("Nothing to change.",))

        # 3e. No-bulk: same result as normal but one PATCH per plugin
        restore_to_initial()
        test("--enable-only --no-bulk (individual API calls)",
             "--enable-only", "--no-bulk", "--skip-snapshot")

        # 3f. Enable-one: only the target plugin should be enabled
        restore_to_initial()
        test(f"--enable-one {SINGLE_PLUGIN_TARGET}",
             "--enable-one", SINGLE_PLUGIN_TARGET, "--skip-snapshot")
        assert_only_enabled(f"--enable-one {SINGLE_PLUGIN_TARGET}", SINGLE_PLUGIN_TARGET)

        # 3g. Restore from named snapshot; the enable-one end-state gives the restore meaningful work
        test("--restore-snapshot test_manual",
             "--restore-snapshot", "test_manual", "--skip-snapshot")
        assert_matches_snapshot("--restore-snapshot test_manual", "test_manual")

        # 3h. Restore with --enable-only (only adds missing plugins, disables nothing)
        restore_to_initial()
        test("--restore-snapshot test_manual --enable-only",
             "--restore-snapshot", "test_manual", "--enable-only", "--skip-snapshot")

        # 3i. Restore most-recent snapshot (omit NAME → latest)
        restore_to_initial()
        test("--restore-snapshot (omit NAME, uses latest)",
             "--restore-snapshot", "--skip-snapshot")

        # Group 4: Auto-snapshot behaviour
        print("\n[Group 4]  Auto-snapshot behaviour")

        # Use --enable-one first to put the instance in a known sparse state
        # so --enable-only is guaranteed to have plugins to enable.
        cli("--enable-one", SINGLE_PLUGIN_TARGET, "--skip-snapshot")
        snaps_before = set(SNAPSHOTS_DIR.glob("auto_*.yaml"))

        test("Auto-snapshot is created after a successful sync",
             "--enable-only")          # no --skip-snapshot

        snaps_after = set(SNAPSHOTS_DIR.glob("auto_*.yaml"))
        record("A new auto_*.yaml snapshot appeared",
               len(snaps_after - snaps_before) == 1,
               f"expected 1 new auto snapshot, got {len(snaps_after - snaps_before)}")

        snaps_before_skip = snaps_after
        test("--skip-snapshot suppresses auto-snapshot",
             "--enable-only", "--skip-snapshot")
        snaps_after_skip = set(SNAPSHOTS_DIR.glob("auto_*.yaml"))
        record("No new auto snapshot created with --skip-snapshot",
               snaps_after_skip == snaps_before_skip,
               "a new auto_*.yaml appeared despite --skip-snapshot" if snaps_after_skip != snaps_before_skip else "")

        # Group 5: Error handling
        print("\n[Group 5]  Error handling")

        test("--enable-one with unknown plugin name exits non-zero",
             "--enable-one", "this-plugin-does-not-exist-xyzzy",
             expect_exit=1)

        test("--restore-snapshot with unknown name exits non-zero",
             "--restore-snapshot", "this-snapshot-does-not-exist-xyzzy",
             expect_exit=1)

    finally:
        # Teardown: always restore and optionally clean up
        print("\n[Teardown]")
        passed, output = cli("--restore-snapshot", "test_initial", "--skip-snapshot")
        if passed:
            print("  Instance restored to initial state.")
        else:
            print(f"  WARNING: final restore may have failed.")
            print(f"  Run manually: python plugin_manager.py --restore-snapshot test_initial")
            if VERBOSE:
                print(f"  Output: {output[:300]}")

        if not args.keep:
            cleanup_created_snapshots(snapshots_before_run)
        else:
            print("  Test snapshots kept (--keep was passed).")

    # Summary
    total = _passed + _failed
    print(f"\n{'='*62}")
    print(f"Results: {_passed}/{total} passed", end="")
    if _failed:
        print(f",  {_failed} failed\n")
        print("Failed tests:")
        for failure in _failure_list:
            print(f"  - {failure}")
    else:
        print(", all passed")
    print("=" * 62)
    sys.exit(0 if _failed == 0 else 1)


if __name__ == "__main__":
    main()
