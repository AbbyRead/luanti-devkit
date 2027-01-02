# History coverage

Repo HEAD: `35b447c783fa8a5f89398302be44355563697dfc`

One runtime registry dump per release, labelled by tag name. Written by `history_coverage.py` from the files in `dumps/`.

Per name (nodes, craftitems, tools): description, groups, modname, stack_max, drawtype, tiles,
inventory_image, wield_image, mesh, paramtype, paramtype2, `made_by` and `used_in` (core,
machine and inventory-guide recipes). Schema 3 dumps add overlay_tiles, special_tiles, node_box,
selection_box, drop, light_source and callbacks. Entities: visual props. Plus aliases, LBMs, ABMs, crafts.

Names = nodes + craftitems + tools + entities. 55 of 55 dumps ok.

| Tag | Status | Names | Reason |
| --- | --- | --- | --- |
| 1 | ok | 15 |  |
| 2 | ok | 18 |  |
| 3 | ok | 25 |  |
| 4 | ok | 27 |  |
| 5 | ok | 27 |  |
| 6 | ok | 28 |  |
| 7 | ok | 33 |  |
| 8 | ok | 33 |  |
| 9 | ok | 34 |  |
| 10 | ok | 40 |  |
| 11 | ok | 87 |  |
| 12 | ok | 98 |  |
| 13 | ok | 172 |  |
| 14 | ok | 196 |  |
| 15 | ok | 237 |  |
| 16 | ok | 256 |  |
| 17 | ok | 265 |  |
| 18 | ok | 271 |  |
| 19 | ok | 271 |  |
| 20 | ok | 314 |  |
| 21 | ok | 320 |  |
| 22 | ok | 328 |  |
| 23 | ok | 338 |  |
| 24 | ok | 338 |  |
| 25 | ok | 338 |  |
| 26 | ok | 340 |  |
| 27 | ok | 498 |  |
| 28 | ok | 663 |  |
| 29 | ok | 673 |  |
| 30 | ok | 677 |  |
| 31 | ok | 680 |  |
| 32 | ok | 680 |  |
| 33 | ok | 718 |  |
| 34 | ok | 759 |  |
| 35 | ok | 759 |  |
| 36 | ok | 810 |  |
| 37 | ok | 810 |  |
| 38 | ok | 887 |  |
| 39 | ok | 887 |  |
| 40 | ok | 895 |  |
| 41 | ok | 1499 |  |
| 42 | ok | 1503 |  |
| 43 | ok | 1507 |  |
| 44 | ok | 1508 |  |
| 45 | ok | 1510 |  |
| 45.1 | ok | 1510 |  |
| 46 | ok | 2308 |  |
| 46.1 | ok | 2309 |  |
| 47 | ok | 2507 |  |
| 48 | ok | 2591 |  |
| 48.1 | ok | 2593 |  |
| 49 | ok | 2593 |  |
| 50 | ok | 2618 |  |
| 51 | ok | 2594 |  |
| HEAD | ok | 2645 |  |
