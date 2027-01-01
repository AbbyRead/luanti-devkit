#!/usr/bin/env python3
"""Shared dump identity and ordering for the migration scripts.

A dump is identified by `meta.label` (the tag name, `HEAD`, or a fixture label
such as `dev`), falling back to the file name stem (`registry_2.json` -> `2`).
`meta.game_version` is never used: a release that does not bump it repeats the
previous one, so it cannot tell two dumps apart.

Dumps live in one flat folder. A leftover `full/` subfolder that still holds
dumps is an error, so no release is dropped without notice.

Releases are the git tags that releases.py reads as versions, in version order
(`release_tags`). The set is open: no lists, no bounds.

Duplicate labels: when distinct files claim one label, those files fall back
to their file-name labels; a collision that remains is an error.

Order: a dump is read by its tag (`meta.tag`), else by its label. Versions
sort by number (`1` < `v2` < `2.1` < `10` < `10.10`) and `HEAD` is always
last. A dump with no version number is placed by git ancestry
(`order_snapshots`). Where ancestry cannot place it, the given order is kept
with `HEAD` moved to the end. `keep_order` keeps the given order as it is.

As a command, it prints the ordered file names, one per line:

    python3 <devkit>/migration/dumplib.py [--keep-order] FILE_OR_DIR...

Python 3 stdlib only.
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import releases  # noqa: E402

NO_SCHEME = ("", "")
NAME_RE = re.compile(r"^[^:\s]+:[^:\s]+$")


class DumpError(Exception):
    """Unreadable or invalid dump input. Scripts turn it into their exit code 2."""


# Known run-to-run noise in game descriptions: sbz_power picks the unit prefix
# of 10^9 by `pairs()` order, so it reads "1 GCj" or "1000 MCj" per run.
# Dumps store the canonical form so reruns produce no diff.
NOISE_LINE_RE = re.compile(r'^\s*"sbz_power:(?:real_)?creative_battery": ')
NOISE_FROM = "Stores 1000 MCj"
NOISE_TO = "Stores 1 GCj"


def normalize_text(text):
    """Return dump file text with known noise rewritten to its canonical form."""
    out = []
    for line in text.split("\n"):
        if NOISE_LINE_RE.match(line):
            line = line.replace(NOISE_FROM, NOISE_TO)
        out.append(line)
    return "\n".join(out)


# Schema 3 leaves these out when they hold the engine default.
OMITTED_DEFAULTS = {"light_source": 0}


def field(entry, key, schema):
    """(known, value) of KEY in a dumped definition of a dump of SCHEMA.

    A key that an older dump lacks is unknown, not a default.
    """
    if key in entry:
        return True, entry[key]
    if key in OMITTED_DEFAULTS and (schema or 0) >= 3:
        return True, OMITTED_DEFAULTS[key]
    return False, None


def is_head(label):
    return isinstance(label, str) and label.upper() == "HEAD"


def version_key(name, scheme=NO_SCHEME):
    """Sort key: versions by number, HEAD last. None for other names.

    SCHEME is releases.scheme() of the game.
    """
    if is_head(name):
        return (1, ())
    found = releases.parse(str(name), *scheme)
    return (0, tuple(int(p) for p in found[0])) if found else None


def is_versioned(name, scheme=NO_SCHEME):
    """True for `HEAD` and for names releases.py reads as a version."""
    return version_key(name, scheme) is not None


def dump_name(label, meta):
    """The tag LABEL was made from (the label may be a file-safe form of it), else LABEL."""
    tag = (meta or {}).get("tag")
    if not isinstance(tag, str) or not tag or is_head(label):
        return label
    return tag if label in (releases.file_label(tag), re.sub(r"[^A-Za-z0-9_.-]", "_", tag)) else label


def _git(game_repo, *args):
    try:
        proc = subprocess.run(["git", "-C", game_repo] + list(args), capture_output=True, text=True, check=False)
    except OSError as err:
        raise DumpError("cannot run git: %s" % err)
    return proc.returncode, proc.stdout.strip()


def order_snapshots(entries, game_repo):
    """Indices of ENTRIES, a list of (label, name, commit), oldest first and HEAD last.

    Versions keep version order. Any other entry goes right after the newest
    version whose commit it descends from, else right before the first version
    that descends from it. Entries sharing a place follow ancestry. Raise
    DumpError for an entry that cannot be placed.
    """
    scheme = releases.scheme(game_repo)
    keys = [version_key(label if is_head(label) else name, scheme) for label, name, _ in entries]
    idx = range(len(entries))
    head = [i for i in idx if is_head(entries[i][0])]
    versions = sorted((i for i in idx if i not in head and keys[i] and keys[i][0] == 0),
                      key=lambda i: (keys[i], entries[i][1]))
    others = [i for i in idx if i not in head and i not in versions]
    if not others or (not versions and len(others) == 1):
        return versions + others + head

    def stuck(i, why):
        raise DumpError("cannot order %r, which has no version number: %s; "
                        "tag it with a version or remove its dump" % (entries[i][1], why))

    def known(commit):
        return bool(commit and game_repo) and _git(game_repo, "rev-parse", "--verify", "--quiet", commit + "^{commit}")[0] == 0

    def descends(old, new):
        return _git(game_repo, "merge-base", "--is-ancestor", old, new)[0] == 0

    anchors = [(p, entries[i][2]) for p, i in enumerate(versions) if known(entries[i][2])]
    slots = {}
    for i in others:
        commit = entries[i][2]
        if not known(commit):
            stuck(i, "its commit %s is not in the game repo" % (commit[:12] or "(none)"))
        slot = 0
        if versions:
            before = [p for p, old in anchors if descends(old, commit)]
            after = [] if before else [p for p, new in anchors if descends(commit, new)]
            if not before and not after:
                stuck(i, "it is neither before nor after any version in git history")
            slot = max(before) + 1 if before else min(after)
        # A descendant always reaches more commits than its ancestor.
        depth = int(_git(game_repo, "rev-list", "--count", commit)[1])
        slots.setdefault(slot, []).append((depth, entries[i][0], i))
    out = []
    for slot in range(len(versions) + 1):
        out += [i for _, _, i in sorted(slots.get(slot, []))]
        out += versions[slot:slot + 1]
    return out + head


def dump_path(folder, label):
    return os.path.join(folder, "registry_%s.json" % label)


def read_text(path):
    """The file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def stem_label(path):
    """Label from a file name: registry_2.json -> 2, history/2.1.json -> 2.1."""
    stem = os.path.splitext(os.path.basename(path))[0]
    return stem[len("registry_"):] if stem.startswith("registry_") else stem


def dump_label(dump, path=None):
    """meta.label when it is a non-empty string, else the file name stem."""
    label = (dump.get("meta") or {}).get("label") if isinstance(dump, dict) else None
    if isinstance(label, str) and label:
        return label
    return stem_label(path) if path else "?"


def check_layout(folder):
    """Raise DumpError when FOLDER still has dumps in the old `full/` subfolder."""
    full = os.path.join(folder, "full")
    old = glob.glob(os.path.join(full, "registry_*.json"))
    if old:
        raise DumpError("old dump layout: %d dumps in %s; move them into %s (one flat folder)"
                        % (len(old), full, folder))


def dump_files(folder):
    """The registry_*.json files of FOLDER (not history/), sorted by name."""
    check_layout(folder)
    return sorted(glob.glob(os.path.join(folder, "registry_*.json")))


def release_tags(game_repo):
    """releases.release_tags() of the git repo at GAME_REPO.

    ([], []) when GAME_REPO is not a repo; DumpError when git cannot list its tags.
    """
    if not os.path.exists(os.path.join(game_repo, ".git")):
        return [], []
    try:
        return releases.release_tags(game_repo)
    except OSError as err:
        raise DumpError(str(err))


def tag_gaps(game_repo, folder):
    """Lines that name the release tags without a dump, and the tags that are not versions."""
    tags, odd = release_tags(game_repo)
    have = {stem_label(p) for p in dump_files(folder)}
    missing = [t for t in tags if releases.file_label(t) not in have]
    out = []
    if tags and missing:
        out.append("release tags without a dump in %s: %s" % (folder, ", ".join(missing)))
    if odd:
        out.append(releases.warn_text(odd))
    return out


def expand_inputs(paths):
    """Directories become their registry_*.json files (not history/); files stay."""
    out = []
    for p in paths:
        if os.path.isdir(p):
            found = dump_files(p)
            if not found:
                raise DumpError("%s: no registry_*.json files" % p)
            out += found
        else:
            out.append(p)
    return out


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as err:
        raise DumpError("%s: %s" % (path, err))


def label_paths(paths, keep_order=False, game_repo=None):
    """Order file paths by label without loading more than meta.

    Returns [(label, path)], reason. Duplicate labels fall back to file stems.
    """
    pairs = []
    for p in paths:
        data = read_json(p)
        if not isinstance(data, dict):
            raise DumpError("%s: not a JSON object" % p)
        pairs.append((dump_label(data, p), p, data.get("meta")))
    return _order(pairs, keep_order, game_repo)


def resolve_labels(labels, paths):
    """Return labels with duplicates among distinct files replaced by file stems.

    The same file given twice is not a collision. A collision that the stems
    do not resolve raises DumpError.
    """
    real = [os.path.realpath(p) for p in paths]
    out = list(labels)
    for i, lab in enumerate(labels):
        if len({real[j] for j, other in enumerate(labels) if other == lab}) > 1:
            out[i] = stem_label(paths[i])
    seen = {}
    for lab, p, r in zip(out, paths, real):
        if seen.setdefault(lab, (r, p))[0] != r:
            raise DumpError(
                "label %r appears twice (%s, %s); set a distinct meta.label or file name" % (lab, seen[lab][1], p)
            )
    return out


def _order(items, keep_order, game_repo):
    """[(label, path)] and reason for ITEMS of (label, path, meta)."""
    labels = resolve_labels([l for l, _, _ in items], [p for _, p, _ in items])
    pairs = [(l, p) for l, (_, p, _) in zip(labels, items)]
    reason = "--keep-order"
    idx = list(range(len(pairs)))
    if not keep_order:
        metas = [m or {} for _, _, m in items]
        entries = [(l, dump_name(l, m), str(m.get("commit") or "")) for l, m in zip(labels, metas)]
        try:
            idx, reason = order_snapshots(entries, game_repo), ""
        except DumpError as err:
            idx.sort(key=lambda i: is_head(labels[i]))
            reason = "non-versioned label: %s" % err
    return [pairs[i] for i in idx], reason


def load_ordered(paths, keep_order=False, check=None, game_repo=None):
    """Load dumps (files or directories) and order them by label.

    Each dump gets `_label` and `_path`. `check(data)` may raise ValueError for
    a wrong kind of file. Returns (dumps, reason).
    """
    items = []
    for p in expand_inputs(paths):
        data = read_json(p)
        try:
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            if check:
                check(data)
        except ValueError as err:
            raise DumpError("%s: %s" % (p, err))
        data["_path"] = p
        items.append((dump_label(data, p), data))
    ordered, reason = _order([(l, d["_path"], d.get("meta")) for l, d in items], keep_order, game_repo)
    by_path = {}
    for _, d in items:
        by_path.setdefault(d["_path"], d)
    out = []
    for lab, p in ordered:
        d = by_path[p]
        d["_label"] = lab
        out.append(d)
    return out, reason


def main(argv=None):
    ap = argparse.ArgumentParser(description="Print dump files ordered by label (versions numeric, HEAD last).")
    ap.add_argument("paths", nargs="+", help="dump files or directories of registry_*.json")
    ap.add_argument("--tag-gaps", metavar="GAME_REPO", help="instead, print the release tags of GAME_REPO without a dump in the folder")
    ap.add_argument("--keep-order", action="store_true", help="keep the given order")
    ap.add_argument("--labels", action="store_true", help="print `label<TAB>path` instead of the path")
    args = ap.parse_args(argv)
    try:
        if args.tag_gaps:
            for line in tag_gaps(args.tag_gaps, args.paths[0]):
                print(line)
            return 0
        ordered, _ = label_paths(expand_inputs(args.paths), args.keep_order)
    except DumpError as err:
        sys.stderr.write("dumplib: %s\n" % err)
        return 2
    for label, path in ordered:
        print("%s\t%s" % (label, path) if args.labels else path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
