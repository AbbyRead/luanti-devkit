# Break It, See It Fail, Fix It

[Index](../README.md) | [Setup](SETUP.md) | [Outcomes](OUTCOMES.md)

This works for any Luanti game. Here it uses a throwaway one, so your own files
are safe. It needs `devkit` on `PATH` and a Luanti server
([Setup](SETUP.md)). Run the blocks in order, in one shell.

## Make a Tiny Game

```sh
mkdir -p toygame/mods/toy
cd toygame
printf 'title = Toy Game\n' > game.conf
printf 'name = toy\n' > mods/toy/mod.conf
cat > mods/toy/init.lua <<'END'
core.register_node("toy:stone", {
    description = "Toy Stone",
    tiles = {"toy_stone.png"},
})
END
git init -q
git add .
git commit -qm "Add toy:stone"
devkit run HEAD
```

The first line of the output:

    HEAD boot: ok - suite passed (engine 5.18.0) (verified headless)

Your engine version may differ. The missing texture does not matter: a headless
run cannot see it.

## Break It

Add an item whose name lacks the mod's prefix:

```sh
echo 'core.register_craftitem("dust", {description = "Dust"})' >> mods/toy/init.lua
git commit -qam "Add dust"
devkit run HEAD
```

`devkit run` tests committed files only, hence the commit.

## See It Fail

The run exits 2 and starts like this (shortened):

    HEAD boot: unbootable [crash] - ModError: ...: Name dust does not follow
    naming conventions: "toy:" or ":" prefix required (engine 5.18.0)
    log: ...

The `log:` line names the full server log.

## Fix It

```sh
sed -i.bak 's/"dust"/"toy:dust"/' mods/toy/init.lua
rm mods/toy/init.lua.bak
git commit -qam "Prefix the dust item"
devkit run HEAD
```

It ends `ok` again.

## A Break That Boot Misses

Renaming a node boots fine, but old worlds still hold the old name. Compare the
last two commits:

```sh
sed -i.bak 's/toy:stone/toy:rock/' mods/toy/init.lua
rm mods/toy/init.lua.bak
git commit -qam "Rename stone to rock"
devkit run HEAD
devkit migration manifest --diff HEAD~1 HEAD
```

`run` says `ok`. The diff exits 1 and reports:

    | UNCOVERED | `toy:stone` | node | no alias, no LBM |

Fix it with an alias:

```sh
echo 'core.register_alias("toy:stone", "toy:rock")' >> mods/toy/init.lua
git commit -qam "Alias the old stone name"
devkit migration manifest --diff HEAD~2 HEAD
```

It now exits 0:

    | aliased | `toy:stone` | node | -> toy:rock, target exists |

This needs no [`migrate` mod](MIGRATION.md#without-the-migrate-mod). The diff
leaves registry dumps in `migration/dumps/`; until you commit or delete them,
`devkit run` notes that untracked files were not tested.

When done, leave and remove the folder:

```sh
cd ..
rm -rf toygame
```
