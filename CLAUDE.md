# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

studydash is an Omarchy shell (Quickshell) plugin (`ra.studydash`, see `manifest.json`) plus a bundled Python CLI. It answers "am I on pace to finish my course by its deadline?" README.md documents user-facing behaviour, config keys and the maths. Keep it in sync when behaviour changes.

## Commands

```bash
python3 -m unittest discover -s tests          # all tests (CI runs on Python 3.11 and 3.13)
python3 -m unittest tests.test_studydash.Course.test_behind_when_actual_is_under_required   # one test
python3 -m py_compile bin/studydash            # CI also compiles the script
omarchy plugin validate .
qmllint -I /usr/share/omarchy/shell -I /usr/lib/qt6/qml *.qml
```

There is no build step and there are no dependencies outside the standard library. Python 3.11 or newer is required because `tomllib` is used for the config.

## Architecture

**One writer, dumb renderers.** `bin/studydash` (a single extensionless Python file) is the only thing that computes anything. `collect()` builds `~/.local/state/studydash/stats.json`, and the QML reads it and renders it without fetching, shelling out or computing. If a number on screen is wrong, fix it in the CLI and not in the QML. Every status string is decided in Python: `ahead`, `on_track`, `behind`, `unknown`, and `done`. `done` is set at 100%, before the deadline and stale checks. It clears `percent_per_week_required`, renders in the accent colour, and the card prompts `studydash course new` instead of showing a pace. The same goes for labels such as the review `stage`/`stages` ("rev 1/3").

**Data flow:**
- The logs in `~/.local/state/studydash/` are `sessions.jsonl`, `progress.jsonl`, `rooms.jsonl` and `rewards.json`. They are **append-only**: nothing ever rewrites or deletes a line. Policies such as the 4h session cap, the 60s minimum, the 28-day pace window and the review intervals are applied at *read* time in the `build_*` functions, so changing a setting re-reads the whole history. Do not add code that mutates the logs.
- **Course boundary:** a `{"date", "at", "course_start": <name>, "previous": <old name>}` line in `progress.jsonl` is the *only* thing that separates one course from the next. `build_course` counts only the lines after the latest marker (`current_course_rows`). Only `studydash course new` writes a marker. `setup --reconfigure` must never write one, and nothing may filter on the course name, so renaming a course or fixing a typo keeps its history. Older lines with no marker before them belong to the first course and need no migration. `course_segments` turns the markers into courses for the history page. Older markers may lack `previous` (the course before them is then called "earlier course") or `at` (the boundary is then local midnight of `date`, made timezone-aware so it compares safely with session timestamps).
- **Session counting:** `counted_sessions` is the single rule for how much a session counts (the 60s minimum and the 4h cap). `build_hours` (the 4-week card) and `build_history` both use it and bucket by session *end* date, so the card always equals the last four weeks of history. Never count sessions anywhere else.
- `session.current` and `reward.current` hold the start time of a running clock. A session and a reward break can't run at the same time, and an existing current file is never overwritten.
- `stats.json` is rewritten atomically (`write_json_atomic`) by `collect()`. That runs from the systemd user timer (`systemd/studydash.timer`, every 15 min, which calls `~/.local/bin/studydash collect`) and also at the end of mutating commands (`session stop`, `log`, `review`, `course new`, `setup`, `status`).
- The "still studying?" and reward reminders are transient systemd timers (`schedule_nudge`/`cancel_nudge`, units `studydash-session-timer` and `studydash-reward-timer`), so they fire even under DND or after the CLI exits.

**Config:** the defaults are module-level constants at the top of `bin/studydash`. `load_config()` parses `~/.config/studydash/config.toml` and validates it against `CONFIG_KEYS` (an invalid value gives a warning and the default is kept), then `apply_config()` overwrites the globals. `main()` applies the config for every command except `setup` and `uninstall`. `setup_config` (used by `setup --reconfigure` and `course new`) edits an existing config in place through `set_course_values`. It changes only the `[course]` name, target_date and weekly_hours lines, keeps every other byte, reads the result back with tomllib before writing, and leaves a `.bak` copy. If the read-back fails, config.toml is left byte-for-byte untouched and the command returns non-zero; it never falls back to the template, because that would wipe the user's keys. Only a missing file gets the full `config_text()` template. When you add a setting, add the constant, the `CONFIG_KEYS` entry, the commented line in the `config_text()` template and the README table row.

**QML side:**
- `Dashboard.qml` is the overlay entry point. It is `keepLoaded`, and the shell toggles it with `omarchy-shell shell toggle ra.studydash`. It reads stats.json through a `FileView` and shows "not set up" when `configured` is false, and stale data when the time passes `stale_after`.
- `SessionBadge.qml` watches `session.current`. Its stop click runs the CLI *inside the plugin folder* (`cliPath`), so it works before `setup` has created `~/.local/bin/studydash`.
- H toggles `root.page` between `"now"` and `"history"`. `HistoryPage.qml` renders `stats.history`, and drops the oldest weeks from view when they don't fit (layout only).
- `WeekBars`, `RevisionList` and `ZoneCard` are presentational components.
- Colours must come from the shell's `Color`/`Style` singletons (the menu surface tokens) so that themes apply. `unknown` renders muted and never as a pass, and the load card never uses the accent colour.

**Install model:** `studydash setup` writes the config, symlinks `~/.local/bin/studydash` to the CLI inside the plugin folder (so `omarchy plugin update` updates both), and installs and enables the systemd units. It must be safe to re-run. `uninstall` reverses this and keeps the user's data.

## Tests

`tests/test_studydash.py` loads the extensionless script by path with `SourceFileLoader`, and loads a fresh module per test so `apply_config` can't leak between tests. Tests cover the pure `build_*` and config logic by passing data in directly or using a temp dir. They must never touch the real `~/.local/state` or `~/.config`.

## License

PolyForm Noncommercial 1.0.0 (relicensed from MIT after commit `1dba7b5`).
