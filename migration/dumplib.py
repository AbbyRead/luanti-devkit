#!/usr/bin/env python3
"""Shared dump identity and ordering for the migration scripts.

A dump is identified by `meta.label` (the tag name, `HEAD`, or a fixture label
such as `dev`), falling back to the file name stem (`registry_2.json` -> `2`).
`meta.game_version` is never used: a release that does not bump it repeats the
previous one, so it cannot tell two dumps apart.

Dumps live in one flat folder. A leftover `full/` subfolder that still holds
dumps is an error, so no release is dropped without notice.

Releases are the git tags that read as versions, in version order
(`release_tags`). The set is open: no lists, no bounds.

Duplicate labels: when distinct files claim one label, those files fall back
to their file-name labels; a collision that remains is an error.

Order: numeric version labels sort numerically (`1` < `2` < `2.1` < `10` <
`10.10`), `HEAD` is always last. This is what `sort -V` gets wrong (it puts
`2.1` before `2`). When any label is not a version (`dev`, `old`, `new`), or
`keep_order` is set, the given order is kept.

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

VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")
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


def is_head(label):
    return isinstance(label, str) and label.upper() == "HEAD"


def is_versioned(label):
    """True for `HEAD` and for numeric labels such as 2, 2.1."""
    return is_head(label) or bool(VERSION_RE.match(str(label)))


def version_key(label):
    """Sort key: numeric labels by number, HEAD last. None for other labels."""
    if is_head(label):
        return (1, ())
    if VERSION_RE.match(str(label)):
        return (0, tuple(int(p) for p in label.split(".")))
    return None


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


def order_labels(labels, keep_order=False):
    """Return (indices in output order, reason the given order was kept or '')."""
    idx = list(range(len(labels)))
    if keep_order:
        return idx, "--keep-order"
    odd = [l for l in labels if not is_versioned(l)]
    if odd:
        return idx, "non-versioned label %s" % ", ".join(sorted(set(odd)))
    return sorted(idx, key=lambda i: version_key(labels[i])), ""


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
    """(version tags oldest first, other tags sorted) of the git repo at GAME_REPO.

    ([], []) when GAME_REPO is not a repo; DumpError when git cannot list its tags.
    """
    if not os.path.exists(os.path.join(game_repo, ".git")):
        return [], []
    try:
        proc = subprocess.run(["git", "-C", game_repo, "tag"], capture_output=True, text=True, check=False)
    except OSError as err:
        raise DumpError("cannot run git: %s" % err)
    if proc.returncode != 0:
        raise DumpError("git tag failed in %s: %s" % (game_repo, proc.stderr.strip()))
    tags = proc.stdout.split()
    good = sorted((t for t in tags if VERSION_RE.match(t)), key=version_key)
    return good, sorted(t for t in tags if not VERSION_RE.match(t))


def tag_gaps(game_repo, folder):
    """Lines that name the release tags without a dump, and the tags that are not versions."""
    tags, odd = release_tags(game_repo)
    have = {stem_label(p) for p in dump_files(folder)}
    missing = [t for t in tags if t not in have]
    out = []
    if tags and missing:
        out.append("release tags without a dump in %s: %s" % (folder, ", ".join(missing)))
    if odd:
        out.append("not version tags (ignored): %s" % ", ".join(odd))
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


def label_paths(paths, keep_order=False):
    """Order file paths by label without loading more than meta.

    Returns [(label, path)], reason. Duplicate labels fall back to file stems.
    """
    pairs = []
    for p in paths:
        data = read_json(p)
        if not isinstance(data, dict):
            raise DumpError("%s: not a JSON object" % p)
        pairs.append((dump_label(data, p), p))
    return _order(pairs, keep_order)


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


def _order(pairs, keep_order):
    labels = resolve_labels([l for l, _ in pairs], [p for _, p in pairs])
    pairs = [(l, p) for l, (_, p) in zip(labels, pairs)]
    idx, reason = order_labels(labels, keep_order)
    return [pairs[i] for i in idx], reason


def load_ordered(paths, keep_order=False, check=None):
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
    ordered, reason = _order([(l, d["_path"]) for l, d in items], keep_order)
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
