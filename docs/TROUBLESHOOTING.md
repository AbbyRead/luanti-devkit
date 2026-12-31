# Troubleshooting

[Index](../README.md) | [Outcomes and Output Files](OUTCOMES.md) | [Setup](SETUP.md)

| Symptom | Cause and fix |
| --- | --- |
| A Luanti window or main menu opens | `LUANTI_BIN` is a client build and was started without `--server`. `run.sh` adds the flag when `--help` lists it; check the `run.sh: binary:` line on stderr for the mode it chose. |
| `unbootable [crash]` with an odd reason | Open `<ref>.<suite>.log.txt` (its path is printed for every non-`ok` run). The reason prefers `FATAL`, `ModError` and runtime error lines; with none it says no result was written, with the exit status. |
| `error [tool]` or `error [bind]` (exit 70) | Not the ref's fault: no usable server binary or libs (`run.sh: tool error:` line in `run.txt`), or a busy port (only likely with `DEVKIT_HEADLESS_PORT` set). Fix the machine and rerun. |
| `error` "submodule(s) not available locally" | Run `devkit fetch REF` (or `devkit fetch --all`); see [Fetch Submodules](COMMANDS.md#fetch-submodules). |
| An old release crashes on load | Check the `(engine ...)` note first: a newer engine may reject what the release's engine accepted. To confirm, [rerun on an older engine](COMMANDS.md#rerun-on-an-older-engine). `devkit scan index --window DAYS` lists engines of that time, and `devkit scan --match-engine` reruns on a built one; see [Engine Matching](COMMANDS.md#engine-matching). A `hint:` line under the failure names a shim that handles an error in the log; no line means no shim that is off matched. See [Compat Shims](COMMANDS.md#compat-shims). |
| `missing_deps` | The ref lists mods it does not contain. Skip that ref. |
| Exit 64 "suite X needs ..." | The suite needs input data first. The message names the command that supplies it; see [Need Input First](SUITES.md#need-input-first). |
| Empty world when playing a ref in-game | Skyblock: Zero: expected, as the code places one Core block at 0,0,0. Look down, or type `/core`. |
| No dev commands on an old tag | Older refs may have no dev mod. Make the world with `devkit release`, which injects them. |

## A Release World Misbehaves

Early on, build a fresh copy elsewhere and compare. The old world is not touched,
so you can still inspect it:

    devkit release --luanti-root /tmp/fresh 3
    devkit screenshot --all --luanti-root /tmp/fresh --out /tmp/fresh-shot

Add the options the old world was built with (see its `devkit_release.json`, if
it has one). If only the old world misbehaves, copy it somewhere before you
[rebuild it](RELEASE.md#rebuild-an-install): `update` alone
[keeps most of it](RELEASE.md#update-the-dev-tools).

## Gotchas

- **Shim passes:** a pass with `--compat` means "runs with help", not "runs".
- **Shims and `scan`:** changing shims does not redo a recorded ref; add
  `--force`.
- **Submodule backups:** a git bundle of a game does not include its
  submodules; see [Fetch Submodules](COMMANDS.md#fetch-submodules).
- **Cleanup:** on Ctrl-C, SIGTERM and timeout the runner kills the server tree
  (found via `/proc`, else `ps -A -o pid=,ppid=` on macOS), removes the
  worktree and prunes. A signal that arrives during that cleanup is held until
  it ends. SIGINT is handled explicitly, so this also holds for `cmd &`
  (inherited SIG_IGN). `scan` stops the same way (see
  [Scan Every Tag](RECIPES.md#scan-every-tag)). `remove` holds a signal until the current ref is deleted.
  If a run was killed harder (SIGKILL), check `pgrep -fl devkit_headless`; the
  next `devkit run` or `fixture` removes its worktree. SIGHUP is handled like
  SIGINT unless ignored (`nohup`). The `ps` path is tested with a fake `ps`
  only, not on macOS.
- **`--keep-world` is for reopening:** it keeps the map and the grid files
  only. Other suite output is in `<ref>.<suite>.files/`.
- **Error reasons:** the one-line reason is a best guess from the logs; the `log:` line gives the full `log.txt`.
- **Network:** headless servers disable IPv6 and listen on `127.0.0.1` only.
- **Port:** each run picks a free UDP port, so runs may go in parallel. Set
  `DEVKIT_HEADLESS_PORT` to fix it; a busy one then gives `error [bind]`.
