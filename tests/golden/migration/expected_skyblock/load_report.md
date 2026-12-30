# Headless load report, 2026-01-01

Repo HEAD: `35b447c783fa8a5f89398302be44355563697dfc`

Suite `load` at HEAD (`migration/headless/load.sh`). Each fixture
world (tags 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 45.1, 46, 46.1, 47, 48, 48.1, 49, 50, 51) is replayed with `migrate_ported_manifests` off and on,
then reloaded 3 times (run0 = first load at HEAD). Verified headless only.

## Pass/fail

| Check | Result | Note |
|---|---|---|
| 1 off: all runs pass suite checks | PASS | first load: 6 nodes, 6 changed, 4 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 1 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 1 on: all runs pass suite checks | PASS | first load: 6 nodes, 6 changed, 4 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 1 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 2 off: all runs pass suite checks | PASS | first load: 6 nodes, 6 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 2 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 2 on: all runs pass suite checks | PASS | first load: 6 nodes, 6 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 2 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 3 off: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 3 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 3 on: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 3 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 4 off: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 4 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 4 on: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 4 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 5 off: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 5 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 5 on: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 5 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 6 off: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 6 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 6 on: all runs pass suite checks | PASS | first load: 5 nodes, 4 changed, 8 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 6 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 7 off: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 10 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 7 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 7 on: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 10 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 7 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 8 off: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 10 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 8 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 8 on: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 10 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 8 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 9 off: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 10 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 9 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 9 on: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 10 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 9 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 10 off: all runs pass suite checks | PASS | first load: 10 nodes, 9 changed, 13 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 10 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 10 on: all runs pass suite checks | PASS | first load: 10 nodes, 9 changed, 13 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 10 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 11 off: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 17 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 11 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 11 on: all runs pass suite checks | PASS | first load: 7 nodes, 6 changed, 17 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 11 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 12 off: all runs pass suite checks | PASS | first load: 15 nodes, 13 changed, 38 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 12 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 12 on: all runs pass suite checks | PASS | first load: 15 nodes, 13 changed, 38 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 12 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 13 off: all runs pass suite checks | PASS | first load: 16 nodes, 14 changed, 41 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 13 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 13 on: all runs pass suite checks | PASS | first load: 16 nodes, 14 changed, 41 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 13 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 14 off: all runs pass suite checks | PASS | first load: 14 nodes, 12 changed, 40 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 14 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 14 on: all runs pass suite checks | PASS | first load: 14 nodes, 12 changed, 40 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 14 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 15 off: all runs pass suite checks | PASS | first load: 11 nodes, 9 changed, 17 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 15 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 15 on: all runs pass suite checks | PASS | first load: 11 nodes, 9 changed, 17 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 15 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 16 off: all runs pass suite checks | PASS | first load: 11 nodes, 9 changed, 17 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 16 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 16 on: all runs pass suite checks | PASS | first load: 11 nodes, 9 changed, 17 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 16 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 17 off: all runs pass suite checks | PASS | first load: 15 nodes, 13 changed, 21 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 17 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 17 on: all runs pass suite checks | PASS | first load: 15 nodes, 13 changed, 21 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 17 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 18 off: all runs pass suite checks | PASS | first load: 18 nodes, 16 changed, 63 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 18 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 18 on: all runs pass suite checks | PASS | first load: 18 nodes, 16 changed, 63 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 18 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 19 off: all runs pass suite checks | PASS | first load: 18 nodes, 16 changed, 63 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 19 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 19 on: all runs pass suite checks | PASS | first load: 18 nodes, 16 changed, 63 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 19 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 20 off: all runs pass suite checks | PASS | first load: 16 nodes, 14 changed, 61 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 20 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 20 on: all runs pass suite checks | PASS | first load: 16 nodes, 14 changed, 61 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 20 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 21 off: all runs pass suite checks | PASS | first load: 19 nodes, 17 changed, 67 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 21 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 21 on: all runs pass suite checks | PASS | first load: 19 nodes, 17 changed, 67 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 21 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 22 off: all runs pass suite checks | PASS | first load: 23 nodes, 21 changed, 129 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 22 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 22 on: all runs pass suite checks | PASS | first load: 23 nodes, 21 changed, 129 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 22 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 23 off: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 23 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 23 on: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 23 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 24 off: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 24 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 24 on: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 24 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 25 off: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 25 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 25 on: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 25 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 26 off: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 26 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 26 on: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 26 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 27 off: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 27 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 27 on: all runs pass suite checks | PASS | first load: 26 nodes, 23 changed, 145 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 27 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 28 off: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 141 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 28 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 28 on: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 141 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 28 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 29 off: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 29 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 29 on: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 29 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 30 off: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 30 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 30 on: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 30 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 31 off: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 31 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 31 on: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 31 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 32 off: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 32 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 32 on: all runs pass suite checks | PASS | first load: 31 nodes, 27 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 32 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 33 off: all runs pass suite checks | PASS | first load: 32 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 33 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 33 on: all runs pass suite checks | PASS | first load: 32 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 33 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 34 off: all runs pass suite checks | PASS | first load: 32 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 34 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 34 on: all runs pass suite checks | PASS | first load: 32 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 34 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 35 off: all runs pass suite checks | PASS | first load: 32 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 35 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 35 on: all runs pass suite checks | PASS | first load: 32 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 35 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 36 off: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 36 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 36 on: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 36 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 37 off: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 37 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 37 on: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 37 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 38 off: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 38 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 38 on: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 38 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 39 off: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 39 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 39 on: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 136 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 39 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 40 off: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 40 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 40 on: all runs pass suite checks | PASS | first load: 31 nodes, 28 changed, 137 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 40 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 41 off: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 41 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 41 on: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 41 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 42 off: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 42 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 42 on: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 42 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 43 off: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 43 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 43 on: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 43 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 44 off: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 44 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 44 on: all runs pass suite checks | PASS | first load: 30 nodes, 28 changed, 134 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 44 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 45 off: all runs pass suite checks | PASS | first load: 16 nodes, 15 changed, 48 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 45 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 45 on: all runs pass suite checks | PASS | first load: 16 nodes, 15 changed, 48 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 45 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 45.1 off: all runs pass suite checks | PASS | first load: 16 nodes, 15 changed, 48 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 45.1 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 45.1 on: all runs pass suite checks | PASS | first load: 16 nodes, 15 changed, 48 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 45.1 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 46 off: all runs pass suite checks | PASS | first load: 34 nodes, 32 changed, 43 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 46 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 46 on: all runs pass suite checks | PASS | first load: 34 nodes, 32 changed, 43 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 46 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 46.1 off: all runs pass suite checks | PASS | first load: 34 nodes, 32 changed, 43 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 46.1 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 46.1 on: all runs pass suite checks | PASS | first load: 34 nodes, 32 changed, 43 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 46.1 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 47 off: all runs pass suite checks | PASS | first load: 12 nodes, 11 changed, 42 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 47 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 47 on: all runs pass suite checks | PASS | first load: 12 nodes, 11 changed, 42 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 47 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 48 off: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 48 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 48 on: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 48 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 48.1 off: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 48.1 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 48.1 on: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 48.1 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 49 off: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 49 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 49 on: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 49 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 50 off: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 50 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 50 on: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 50 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 51 off: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 51 off: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| 51 on: all runs pass suite checks | PASS | first load: 1 nodes, 0 changed, 0 stack entries, 0 unknown stacks, 0 log errors, 0 stub objects |
| 51 on: reload idempotent (entities, nodes, stacks) | PASS | reloads 3; run0->run1 gained smartshop:quad_upright_sprite +1 |
| extras off: failure-path entities | PASS | 21 cases |
| extras off: recipes registered | PASS | 3433 engine crafts, 323 adapter crafts |
| extras off: no log errors | PASS |  |
| extras on: failure-path entities | PASS | 21 cases |
| extras on: recipes registered | PASS | 3433 engine crafts, 323 adapter crafts |
| extras on: no log errors | PASS |  |

## Entities by name and count (runs 0..3)

Counts inside radius 80 of the fixture after settling. Seeded extras are placed
in run0 and counted from run0 on.

**1 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**1 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**10 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**10 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**11 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**11 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**12 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 1 | 1 | 1 | 1 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**12 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 1 | 1 | 1 | 1 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**13 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**13 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**14 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**14 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**15 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**15 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**16 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**16 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**17 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**17 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**18 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**18 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**19 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**19 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**2 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**2 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**20 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**20 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**21 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**21 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**22 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**22 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**23 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**23 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**24 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**24 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**25 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**25 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**26 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**26 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**27 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**27 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**28 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**28 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**29 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**29 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**3 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**3 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**30 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**30 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**31 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**31 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**32 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**32 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**33 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**33 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**34 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**34 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**35 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**35 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**36 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**36 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**37 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**37 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**38 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**38 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**39 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**39 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**4 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**4 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**40 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**40 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**41 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**41 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**42 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**42 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**43 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**43 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**44 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**44 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 2 | 2 | 2 | 2 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**45 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**45 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**45.1 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**45.1 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**46 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**46 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**46.1 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**46.1 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**47 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**47 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_asteroids:gravitational_attractor_entity` | 2 | 2 | 2 | 2 |
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**48 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**48 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**48.1 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**48.1 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**49 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**49 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**5 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**5 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**50 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**50 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**51 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**51 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**6 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**6 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**7 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**7 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**8 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**8 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**9 off**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

**9 on**

| entity | run0 | run1 | run2 | run3 |
|---|---|---|---|---|
| `sbz_luacontroller_devices:screen_entity` | 1 | 1 | 1 | 1 |
| `sbz_meteorites:meteorite` | 1 | 1 | 1 | 1 |
| `smartshop:quad_upright_sprite` | 0 | 1 | 1 | 1 |

## Setting off vs on

| Tag | Nodes | Stacks | Entities | Result |
|---|---|---|---|---|
| 1 | same | same | same | PASS |
| 2 | same | same | same | PASS |
| 3 | same | same | same | PASS |
| 4 | same | same | same | PASS |
| 5 | same | same | same | PASS |
| 6 | same | same | same | PASS |
| 7 | same | same | same | PASS |
| 8 | same | same | same | PASS |
| 9 | same | same | same | PASS |
| 10 | same | same | same | PASS |
| 11 | same | same | same | PASS |
| 12 | same | same | same | PASS |
| 13 | same | same | same | PASS |
| 14 | same | same | same | PASS |
| 15 | same | same | same | PASS |
| 16 | same | same | same | PASS |
| 17 | same | same | same | PASS |
| 18 | same | same | same | PASS |
| 19 | same | same | same | PASS |
| 20 | same | same | same | PASS |
| 21 | same | same | same | PASS |
| 22 | same | same | same | PASS |
| 23 | same | same | same | PASS |
| 24 | same | same | same | PASS |
| 25 | same | same | same | PASS |
| 26 | same | same | same | PASS |
| 27 | same | same | same | PASS |
| 28 | same | same | same | PASS |
| 29 | same | same | same | PASS |
| 30 | same | same | same | PASS |
| 31 | same | same | same | PASS |
| 32 | same | same | same | PASS |
| 33 | same | same | same | PASS |
| 34 | same | same | same | PASS |
| 35 | same | same | same | PASS |
| 36 | same | same | same | PASS |
| 37 | same | same | same | PASS |
| 38 | same | same | same | PASS |
| 39 | same | same | same | PASS |
| 40 | same | same | same | PASS |
| 41 | same | same | same | PASS |
| 42 | same | same | same | PASS |
| 43 | same | same | same | PASS |
| 44 | same | same | same | PASS |
| 45 | same | same | same | PASS |
| 45.1 | same | same | same | PASS |
| 46 | same | same | same | PASS |
| 46.1 | same | same | same | PASS |
| 47 | same | same | same | PASS |
| 48 | same | same | same | PASS |
| 48.1 | same | same | same | PASS |
| 49 | same | same | same | PASS |
| 50 | same | same | same | PASS |
| 51 | same | same | same | PASS |

Registry dump fields, off vs on (name sets, then changed entries):

| Field | Only off | Only on | Changed |
|---|---|---|---|
| abms | 0 | 0 | 0 |
| aliases | 0 | 0 | 0 |
| craftitems | 0 | 0 | 0 |
| crafts | 0 | 0 | 0 |
| entities | 0 | 0 | 3 |
| lbms | 0 | 0 | 0 |
| migrate | 0 | 0 | 0 |
| nodes | 0 | 0 | 0 |
| other_items | 0 | 0 | 0 |
| pipeworks_entities | 0 | 0 | 0 |
| tools | 0 | 0 | 0 |

- `entities`: only off none; only on none; changed `drawers:visual`, `sbz_meteorites:emerging_meteorite`, `sbz_meteorites:meteorite`

Expected: with the setting on, ported entity names become stubs owned by `migrate` and the
manifest entry count rises; replayed worlds end identical either way.

## Still to Check by Eye

- Real player join: inventory sweep, stamp in player meta, no repeat, overflow.
- Look and feel of converted entities and retired items.
- Entities here are checked by name, count and staticdata, not appearance.

## Method Notes

- The harness forceloads a margin around the fixture so moving entities stay counted.
- The failure path spawns entities with `core.add_entity` and explicit staticdata.
- Not covered: player join sweep, entities of mods outside the fixture.
