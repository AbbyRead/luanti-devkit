#!/usr/bin/env python3
"""Compare the registered crafts of two registry dumps.

usage: craft_diff.py BEFORE.json AFTER.json

Prints the crafts only in one dump and exits 1 when they differ (order and
duplicates count as a multiset, order of the list does not). Use it to show
that a craft API change left every existing recipe as it was.
"""

import collections
import json
import sys


def craft_key(craft):
    return json.dumps(craft, sort_keys=True)


def load_crafts(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("crafts") or []


def diff(before, after):
    """Return (only_before, only_after) as lists of crafts."""
    cb = collections.Counter(craft_key(c) for c in before)
    ca = collections.Counter(craft_key(c) for c in after)
    return (
        [json.loads(k) for k in (cb - ca).elements()],
        [json.loads(k) for k in (ca - cb).elements()],
    )


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    before, after = load_crafts(argv[1]), load_crafts(argv[2])
    gone, new = diff(before, after)
    print("crafts: %d before, %d after" % (len(before), len(after)))
    for label, crafts in (("only before", gone), ("only after", new)):
        for craft in crafts:
            print("%s: %s" % (label, craft_key(craft)))
    if gone or new:
        return 1
    print("identical")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
