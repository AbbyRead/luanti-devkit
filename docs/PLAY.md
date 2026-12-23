# Looking at an Old Release In-Game

[Index](../README.md) | [Playable Release Worlds](RELEASE.md)

From the game folder:

    devkit play 4

This adds a detached worktree `sbz_004` next to the game folder and prints
how to open it. It never starts Luanti. Restart Luanti, pick the new entry (it
is also titled "Skyblock: Zero") and make a new world. The game folder's
parent should be named `games`; the command warns if it is not. It refuses if
`sbz_004` already exists.

The `sbz_` prefix and title are Skyblock: Zero's. Another game gets
`<name>_` and its own title (see [Names per Game](RELEASE.md#names-per-game)).

Remove it when done:

    devkit remove 4

`remove` only deletes a worktree `play` made, and refuses if it has local
changes, is locked or has submodules. It also finds the older `sbz_play_4`
name. It deletes what `release` made for the same ref too when `--into` or
`$DEVKIT_INTO` names the folder (see
[Remove and Update](COMMANDS.md#remove-and-update)). The in-game menu step is
not checked headless.

Dev commands such as `/node_grid [layout=NAME] [filter] [spacing]` exist in a `play` game
only on refs that have `sbz_devtools`, and need the `server` privilege.

Versions are padded in the folder name only, so the worktree stays clean. An
older `sbz_4` folder is still removed by `remove 4`, and `play 4` refuses to
add `sbz_004` beside it.
