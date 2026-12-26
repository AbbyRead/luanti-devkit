# What It Is

[Index](../README.md) | [Setup](SETUP.md) | [Playable Release Worlds](RELEASE.md)

`devkit` tests **any git ref** (tag, branch, commit) **headlessly**: a
real server, no window, no player. It answers "does this version boot, and what
does a test script see in it?". It cannot show textures, UI or sound, and it is
not a way to play an old release (for that, see [Playable Release Worlds](RELEASE.md)).

A **suite** is a Lua test script. A run works like this:

1. `git worktree add --detach` checks out the ref in a temp dir. Submodules are
   then filled from your local clones or devkit's cache (no network, see
   [Fetch Submodules](COMMANDS.md#fetch-submodules)); if a pinned commit is not
   there, the run is `error` (exit 70) and names the paths.
2. `headless/run.sh` symlinks it as game `devkit_headless`, makes a scratch
   world, and injects the runner mod, `dump.lua`, `node_grid.lua`, suites and
   the project's game adapter, if any.
3. The server runs the suite, writes a JSON result and shuts down.
4. Results are copied out; the worktree, game and world are deleted.

So the game under test needs no helper mod of its own. Your working
tree and your own worlds are not used.
