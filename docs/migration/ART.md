# Lost Art

[Migration Tools](../MIGRATION.md) | [Dump Format](DUMPS.md)

    devkit migration art [--game-repo DIR] [--dumps DIR] --out DIR

Find the art that a release used and HEAD no longer has. Needs
[Pillow](https://pypi.org/project/Pillow/) (exit 4 without it) and a dump of each
release tag and of HEAD: `devkit migration dump TAG... HEAD`. Release tags
without a dump are named and not searched.

## What Counts

- Art is every image and mesh that a release's `tiles`, `overlay_tiles`,
  `special_tiles`, `inventory_image`, `wield_image`, `mesh` or entity textures
  name, found in that release's tree.
  The registering mod's file wins over another mod's file of the same name.
- Images compare by decoded RGBA pixels, ignoring the colour of fully
  transparent pixels; meshes compare by bytes. Art is lost when no file under
  `<mods_dir>` in HEAD is equal to it. Recompressed, moved and renamed files are
  not lost. A change of one pixel value is.
- Items in group `legacy` are stand-ins for old worlds and do not count as users.
- HEAD means the last commit, not the working tree.

Each lost image counts once, however many releases, paths or items had it. A file
that was redrawn twice can so have two rows.

## Hidden Art

Art is hidden when every user in every release had no recipe and was not
`player_accessible`. Entities have neither, so they count as hidden. Hidden art
is listed apart, not dropped: world blocks and state variants are seen in game
without being listed, so look through those sheets too.

## Output

| Path in `--out` | Content |
| --- | --- |
| `MANIFEST.csv` | One row per lost file, see below. |
| `old_art.zip` | The old files, as `<last release>/<path in the repo>`. |
| `sheets/<mod>.png` | Each old image beside the current file of the same name, if any. Tall animation strips show their first frame. |
| `sheets/<mod>_hidden.png` | The same for hidden art. |

Meshes are in the manifest and the zip but not on the sheets. A rerun into the
same folder replaces these files.

| Column | Content |
| --- | --- |
| `mod`, `file`, `kind` | Owning mod, path in the newest release that used the art, `image` or `mesh`. |
| `hidden` | `yes` or `no`. |
| `first_release`, `last_release`, `releases` | The releases that used it, such as `1-3, 7`. |
| `users` | Items and entities that used it. |
| `current_file` | The file of the same name in HEAD, empty if none. |
| `head_files` | Files that those users name in `registry_HEAD.json`. |
| `same_art_as` | Other old paths with the same pixels. |
| `zip_path` | Where the file is in the zip. |
| `restore` | A `git show` command for the game repo. It overwrites the file at that path, such as a redraw. |

## Not Covered

Art named only by particles, HUDs, formspecs and sounds is not searched, nor is
`overlay_tiles` or `special_tiles` art of a release with a schema 2 dump (dump it
again). Art inside submodules is not searched; the command names them. Engine textures such as `blank.png` are
in no tree and are listed as a warning.
