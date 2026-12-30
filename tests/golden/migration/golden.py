#!/usr/bin/env python3
"""Record or compare the output of the migration tools.

    MIGRATE_SRC=../migrate python3 tests/golden/migration/golden.py            compare
    MIGRATE_SRC=../migrate python3 tests/golden/migration/golden.py --record   rewrite expected/

$MIGRATE_SRC is a migrate checkout; it supplies sweep.lua and api.lua for the bake scenarios.
Each scenario runs in a throwaway git repo and nothing is written to the
checkout. The tools come from migration/ here; see command().

Exit: 0 clean (or recorded), 1 differences, 2 bad setup.
"""

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXPECTED = os.path.join(HERE, "expected")
DEVKIT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

DATE = "2026-01-01T00:00:00+00:00"
DIFF_LINES = 60


def stale_wording(text):
    """Give a recorded commit outside HEAD's history one wording.

    report_freshness says which case applies, and that depends on the old
    commits a clone still holds. Apply to both sides of a comparison.
    """
    return re.sub(r"(\brecorded [0-9a-f]+ is )not (?:a commit of this repo|an ancestor of HEAD)$",
                  r"\1not in HEAD's history", text, flags=re.M)


def command(src, argv):
    """Map (tool, args...) to the process that implements it."""
    if argv[0] == "migrate" and "check" in argv:
        i = argv.index("check")
        return [sys.executable, os.path.join(DEVKIT, "devkit.py"), "migration", "check",
                "--keep-going"] + argv[1:i] + argv[i + 1:]
    words = manifest_words(argv)
    if words:
        return [sys.executable, os.path.join(DEVKIT, "devkit.py"), "migration", "manifest"] + words
    return [sys.executable, os.path.join(DEVKIT, "migration", argv[0] + ".py")] + argv[1:]


def manifest_words(argv):
    """`devkit migration manifest` words for ARGV, or None to run the script."""
    tool, rest = argv[0], argv[1:]
    if tool == "bake":
        return ["--baked-check"] + rest
    if tool == "manifest":
        return rest if {"--ledger", "--import", "--scaffold"} & set(rest) else ["--check"] + rest
    if tool == "history_names":
        return ["--history"] + rest
    if tool == "registry_diff" and len(rest) > 1 and all(w.endswith(".json") for w in rest[:2]):
        return ["--diff"] + [w for w in rest if w != "--keep-order"]
    for i, word in enumerate(rest):
        if tool == "migrate" and word == "bake":  # the bake reads no dumps
            return ["--bake"] + rest[i + 1:]
        if tool == "migrate" and word in ("status", "todo", "why", "add", "index"):
            return rest[:i] + ["--" + word] + rest[i + 1:]
    return None


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MIGRATE_", "DEVKIT_", "GIT_"))}
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        LC_ALL="C.UTF-8",
        COLUMNS="100",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="golden",
        GIT_AUTHOR_EMAIL="golden@example.invalid",
        GIT_COMMITTER_NAME="golden",
        GIT_COMMITTER_EMAIL="golden@example.invalid",
        GIT_AUTHOR_DATE=DATE,
        GIT_COMMITTER_DATE=DATE,
    )
    return env


def snapshot(root):
    """{relative path: bytes} of every file outside .git."""
    found = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for name in files:
            path = os.path.join(folder, name)
            with open(path, "rb") as f:
                found[os.path.relpath(path, root).replace(os.sep, "/")] = f.read()
    return found


class Scenario:
    """A temp repo plus the transcript of the commands run in it."""

    def __init__(self, src, tmp):
        self.src = src
        self.tests = os.path.join(DEVKIT, "migration", "tests")
        self.tmp = tmp
        self.game_repo = os.path.join(tmp, "repo")
        self.env = clean_env()
        self.commits = []
        self.log = []

    # ------------------------------------------------------------ setup

    def copy_repo(self, name):
        shutil.copytree(os.path.join(self.tests, name), self.game_repo, dirs_exist_ok=True)

    def put(self, rel, text):
        path = os.path.join(self.game_repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def put_test_file(self, name, rel):
        with open(os.path.join(self.tests, name), encoding="utf-8") as f:
            self.put(rel, f.read())

    def put_dump(self, name, rel, label):
        """Copy a test dump as a snapshot, relabelled for the history tools."""
        with open(os.path.join(self.tests, name), encoding="utf-8") as f:
            data = json.load(f)
        meta = data.setdefault("meta", {})
        meta["label"] = label
        meta.setdefault("commit", "0000000")
        self.put(rel, json.dumps(data, indent=1, sort_keys=True) + "\n")

    def install_api(self):
        """Give the repo the mod API file the bake checks."""
        with open(os.path.join(self.src, "api.lua"), encoding="utf-8") as f:
            self.put("mods/migrate/api.lua", f.read())

    def git(self, *args):
        res = subprocess.run(["git", "-C", self.game_repo] + list(args), env=self.env,
                             check=True, capture_output=True, text=True)
        return res.stdout.strip()

    def commit(self, message):
        if not os.path.isdir(os.path.join(self.game_repo, ".git")):
            os.makedirs(self.game_repo, exist_ok=True)
            self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        self.commits.append(self.git("rev-parse", "HEAD"))
        return self.commits[-1]

    # ------------------------------------------------------------ running

    def run(self, *argv):
        argv = list(argv)
        before = snapshot(self.game_repo)
        res = subprocess.run(command(self.src, argv), cwd=self.game_repo, env=self.env,
                             capture_output=True, timeout=120)
        after = snapshot(self.game_repo)
        out = ["$ %s" % " ".join(argv), "exit %d" % res.returncode]
        for title, data in (("stdout", res.stdout), ("stderr", res.stderr)):
            if data:
                out += ["--- %s" % title, data.decode("utf-8", "replace").rstrip("\n")]
        for rel in sorted(set(before) | set(after)):
            if rel not in after:
                out.append("--- removed %s" % rel)
            elif before.get(rel) != after[rel]:
                out += ["--- %s %s" % ("changed" if rel in before else "created", rel),
                        after[rel].decode("utf-8", "replace").rstrip("\n")]
        self.log.append("\n".join(out))

    def text(self):
        text = "\n\n".join(self.log) + "\n"
        for path, mark in ((self.game_repo, "<GAME_REPO>"), (self.tmp, "<TMP>"), (self.src, "<SRC>")):
            text = text.replace(path, mark)
        for n, full in enumerate(self.commits, 1):
            text = re.sub(r"\b%s[0-9a-f]{0,33}\b" % full[:7], "<HEAD%d>" % n, text)
        return text


# ---------------------------------------------------------------- scenarios


def manifest_repo(s):
    s.copy_repo("manifest_repo")
    s.put_dump("fixture_old.json", "migration/dumps/registry_1.json", "1")
    s.put_dump("fixture_new.json", "migration/dumps/registry_HEAD.json", "HEAD")
    s.commit("fixture")
    old, new = "migration/dumps/registry_1.json", "migration/dumps/registry_HEAD.json"

    # Report
    s.run("manifest", "--game-repo", ".")
    s.run("manifest", "--game-repo", ".", "--old", old, "--new", new)
    s.run("manifest", "--game-repo", ".", "--version", "47")
    s.run("manifest", "--game-repo", ".", "--gates-on", "--old", old, "--new", new)

    # Status, todo, why
    s.run("migrate", "status")
    s.run("migrate", "todo")
    for name in ("m:lost", "m:lost_too", "m:gone", "m:old_ent", "m:fix_exact", "m:dangling",
                 "m:target", "m:new_ent", "m:no_such_name"):
        s.run("migrate", "why", name)

    # History
    s.run("history_names", "--game-repo", ".", "--dumps", "migration/dumps")
    s.run("history_names", "--game-repo", ".", "--dumps", "migration/dumps", "--all")
    s.run("history_names", "--game-repo", ".", "--dumps", "migration/dumps", "--gates-on")
    s.run("history_names", "--game-repo", ".", "--dumps", "migration/dumps", "--no-manifests")
    s.run("dead_names", "--game-repo", ".", "--dumps", "migration/dumps", "--stdout")

    # Index
    s.run("migrate", "index", "--check")
    s.run("migrate", "index")
    s.run("migrate", "index", "--check")

    # Registry diff
    s.run("registry_diff", old, new, "--game-repo", ".")
    s.run("registry_diff", "migration/dumps", "--game-repo", ".", "--strict-desc")

    # Lints and check
    s.run("converter_lint", "--game-repo", ".")
    s.run("converter_lint", "--game-repo", ".", "--strict")
    s.run("alias_lint", "--game-repo", ".")
    s.run("alias_lint", new, "--game-repo", ".")
    s.run("leftover_names", "--manifests", "--game-repo", ".")
    s.run("compat_inventory", old, new, "--game-repo", ".")
    s.run("migrate", "check", "--no-tests")
    s.run("migrate", "check", "--no-tests", "--strict")

    # Ledger and bake
    s.run("manifest", "--game-repo", ".", "--ledger")
    s.run("manifest", "--game-repo", ".", "--ledger", "write")
    s.run("manifest", "--game-repo", ".", "--ledger", "check")
    s.run("bake", "--game-repo", ".")
    s.install_api()
    s.run("migrate", "bake", "--game-version", "49", "--dry-run")
    s.run("migrate", "bake", "--game-version", "49")
    s.run("migrate", "bake", "--game-version", "49", "--allow-partial")
    s.run("bake", "--game-repo", ".")
    s.run("bake", "--game-repo", ".", "--hash")

    # Drafting
    s.run("manifest", "--scaffold")
    s.run("manifest", "--game-repo", ".", "--import", "m", "--dumps", "migration/dumps", "--new", new)


def tutorial_repo(s):
    s.copy_repo("tutorial_repo")
    s.commit("fixture")
    dumps = ("--dumps", "dumps")
    new = "dumps/registry_HEAD.json"

    s.run("migrate", *dumps, "status")
    s.run("migrate", *dumps, "todo")
    s.run("migrate", *dumps, "why", "tutorial_old:glow_lamp")
    s.run("history_names", "--game-repo", ".", *dumps)
    s.run("registry_diff", "dumps", "--game-repo", ".")
    s.run("registry_diff", "dumps", "--game-repo", ".", "--pairs", "consecutive")
    s.run("registry_diff", "dumps", "--game-repo", ".", "--pairs", "ends")

    add = ("add", "rename", "tutorial_old:glow_lamp", "tutorial_lamps:glow_lamp")
    s.run("migrate", *dumps, *add, "--dry-run")
    s.run("migrate", *dumps, "add", "draft", "--guesses")
    s.run("migrate", *dumps, "add", "swap", "tutorial_old:glow_lamp", "--gone", "cut for the test",
          "--decided", "2026-01-01", "--mod", "tutorial_lamps", "--dry-run")
    s.run("migrate", *dumps, "add", "swap", "tutorial_old:glow_lamp", "--inert", "--as", "node",
          "--mod", "tutorial_lamps", "--dry-run")
    s.run("migrate", *dumps, *add)
    s.run("manifest", "--game-repo", ".", "--version", "3", "--old", "dumps/registry_1.json",
          "--old", "dumps/registry_2.json", "--new", new)
    s.run("migrate", *dumps, "why", "tutorial_old:glow_lamp")
    s.run("migrate", *dumps, "todo")
    s.run("migrate", *dumps, "index")
    s.run("migrate", *dumps, "index", "--check")
    s.commit("declare rename")

    s.install_api()
    s.run("migrate", *dumps, "bake", "--game-version", "3")
    s.run("bake", "--game-repo", ".")
    s.run("migrate", *dumps, "check", "--no-tests")


def alias_repo(s):
    s.copy_repo("alias_repo")
    s.put_test_file("alias_dump.json", "alias_dump.json")
    s.commit("fixture")
    s.run("alias_lint", "--game-repo", ".")
    s.run("alias_lint", "alias_dump.json", "--game-repo", ".")


def clean_repo(s):
    s.copy_repo("clean_repo")
    s.put_test_file("leftover_names.txt", "names.txt")
    s.commit("fixture")
    s.run("alias_lint", "--game-repo", ".")
    s.run("converter_lint", "--game-repo", ".")
    s.run("leftover_names", "names.txt", "--game-repo", ".")
    s.run("compat_inventory", "--game-repo", ".")


def compat_repo(s):
    s.copy_repo("compat_repo")
    s.put_test_file("compat_dump_old.json", "dumps/registry_old.json")
    s.put_test_file("compat_dump_new.json", "dumps/registry_new.json")
    s.commit("fixture")
    old, new = "dumps/registry_old.json", "dumps/registry_new.json"
    s.run("compat_inventory", "--game-repo", ".")
    s.run("compat_inventory", old, new, "--game-repo", ".", "--keep-order")
    s.run("compat_inventory", old, new, "--game-repo", ".", "--keep-order", "--include-tests")
    s.run("compat_inventory", old, new, "--game-repo", ".", "--keep-order", "--strict-physical")
    s.run("registry_diff", old, new, "--game-repo", ".", "--keep-order")
    s.run("alias_lint", "--game-repo", ".")


def leftover_repo(s):
    s.copy_repo("leftover_repo")
    s.put_test_file("leftover_names.txt", "names.txt")
    s.put_test_file("leftover_ignore.txt", "ignore.txt")
    s.put_test_file("leftover_dump.json", "aliases.json")
    s.commit("fixture")
    s.run("leftover_names", "names.txt", "--game-repo", ".")
    s.run("leftover_names", "names.txt", "--game-repo", ".", "--ignore", "ignore.txt")
    s.run("leftover_names", "names.txt", "--game-repo", ".", "--show-compat", "--context")
    s.run("leftover_names", "names.txt", "--game-repo", ".", "--exclude", "docs")
    s.run("leftover_names", "aliases.json", "--game-repo", ".")


def bake_fixtures(s):
    """The bake fixtures, one mod each, as a single project."""
    for mod, stem in (("i", "bake_item"), ("c", "bake_converter"), ("r", "bake_retire")):
        kind = "manifest" if mod == "i" else "stub"
        s.put_test_file("fixtures/%s_%s.lua" % (stem, kind), "mods/%s/migrations.lua" % mod)
    for mod, stem in (("i", "bake_item"), ("c", "bake_converter")):
        s.put_test_file("fixtures/%s_code.lua" % stem, "mods/%s/migrations_code.lua" % mod)
    os.makedirs(os.path.join(s.game_repo, "migration"))  # --ledger write does not create it
    s.commit("fixture")
    # Item converters copy sweep.lua out of the game's mod.
    with open(os.path.join(s.src, "sweep.lua"), encoding="utf-8") as f:
        s.put("mods/migrate/sweep.lua", f.read())
    s.install_api()
    s.run("manifest", "--game-repo", ".")
    s.run("converter_lint", "--game-repo", ".")
    s.run("manifest", "--game-repo", ".", "--ledger", "write")
    s.run("migrate", "bake", "--game-version", "3", "--dry-run")
    s.run("migrate", "bake", "--game-version", "3")
    s.run("bake", "--game-repo", ".")
    s.run("migrate", "bake", "--game-version", "3", "--allow-partial")
    s.run("bake", "--game-repo", ".")
    glue = {"recycle": "register_recycle($name, $type, $outputs)"}
    s.put("migrate_project.json", json.dumps({"baked_glue": glue}) + "\n")
    s.run("migrate", "bake", "--game-version", "3")
    s.run("bake", "--game-repo", ".")
    s.run("migrate", "bake", "--game-version", "3", "--no-guard")
    s.run("bake", "--game-repo", ".")


def report_stamps(s):
    s.put("mods/m/init.lua", "-- empty\n")
    first = s.commit("first")
    s.put("mods/m/init.lua", "-- changed\n")
    second = s.commit("second")
    reports = "migration/reports"
    for name, head in (("current", second), ("stale", first)):
        s.put("%s/%s.md" % (reports, name), "# Report\n\nRepo HEAD: `%s`\n" % head)
    s.put(reports + "/unstamped.md", "# Report\n")
    s.put(reports + "/unavailable.json", '{"repo_head": null}\n')
    for extra in ((), ("--exact",), ("--strict",), ("--warn-only",)):
        s.run("report_freshness", "--repo", ".", "--reports", reports, *extra)


SCENARIOS = (manifest_repo, tutorial_repo, alias_repo, clean_repo, compat_repo,
             leftover_repo, bake_fixtures, report_stamps)


# ---------------------------------------------------------------- main


def capture(src):
    results = {}
    for scenario in SCENARIOS:
        with tempfile.TemporaryDirectory(prefix="golden_") as tmp:
            s = Scenario(src, os.path.realpath(tmp))
            scenario(s)
            results[scenario.__name__ + ".txt"] = s.text()
    return results


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", action="store_true", help="rewrite expected/ instead of comparing")
    args = ap.parse_args(argv)
    src = os.environ.get("MIGRATE_SRC")
    if not src or not os.path.isfile(os.path.join(src, "sweep.lua")):
        sys.stderr.write("golden: set MIGRATE_SRC to a migrate checkout\n")
        return 2

    got = capture(os.path.realpath(src))
    old = set(os.listdir(EXPECTED)) if os.path.isdir(EXPECTED) else set()
    commands = sum(len(re.findall(r"^\$ ", t, re.M)) for t in got.values())

    if args.record:
        os.makedirs(EXPECTED, exist_ok=True)
        for name in old - set(got):
            os.remove(os.path.join(EXPECTED, name))
        for name, text in got.items():
            with open(os.path.join(EXPECTED, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        print("Recorded %d commands in %d files." % (commands, len(got)))
        return 0

    bad = []
    for name in sorted(old | set(got)):
        want = read(os.path.join(EXPECTED, name)) if name in old else ""
        have = got.get(name, "")
        if want == have:
            continue
        bad.append(name)
        diff = list(difflib.unified_diff(want.splitlines(), have.splitlines(),
                                         "expected/" + name, "got/" + name, lineterm=""))
        print("\n".join(diff[:DIFF_LINES]))
        if len(diff) > DIFF_LINES:
            print("... %d more diff lines" % (len(diff) - DIFF_LINES))
    if bad:
        print("DIFFERENT: %s" % ", ".join(bad))
        return 1
    print("Clean: %d commands in %d files." % (commands, len(got)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
