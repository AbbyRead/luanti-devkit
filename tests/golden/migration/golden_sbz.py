#!/usr/bin/env python3
"""Record or compare the migration tools' output on Skyblock Zero.

    golden_sbz.py --game DIR [--only NAME,...] [--record]

DIR is a Skyblock Zero clone with its release tags. Each scenario works in a
throwaway clone of the commit in expected_skyblock_zero/COMMIT (--record with
no COMMIT file takes DIR's HEAD), so DIR is never written. The load, probe and
legacy_tips scenarios need $LUANTI_BIN and build their worlds afresh.

Exit: 0 clean (or recorded), 1 differences, 2 bad setup.
"""

import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile

import golden

EXPECTED = os.path.join(golden.HERE, "expected_skyblock_zero")
DEVKIT = golden.DEVKIT
ENTRY = os.path.join(DEVKIT, "devkit.py")
TOOLS = os.path.join(DEVKIT, "migration")

# Releases replayed by load and probe: first, middle, last. More overruns a 300 s shell.
TAGS = "1,45,51"
DATE = "2026-01-01"
DUMPS = "util/migration/dumps"
REPORTS = "util/migration/reports"
TIMEOUT = 290


class Run:
    """A throwaway clone of the game and the transcript of the commands run in it."""

    def __init__(self, game, commit, tmp):
        self.tmp = tmp
        self.game_repo = os.path.join(tmp, "game")
        self.env = golden.clean_env()
        self.env.update(TMPDIR=tmp, DEVKIT_CACHE=os.path.join(tmp, "cache"))
        self.log = []
        self.git("clone", "-q", "--no-checkout", game, self.game_repo, cwd=tmp)
        self.git("checkout", "-q", "--detach", commit)

    def git(self, *args, cwd=None):
        res = subprocess.run(["git"] + list(args), cwd=cwd or self.game_repo, env=self.env,
                             check=True, capture_output=True, text=True)
        return res.stdout

    def run(self, *argv, script=None, keep=(), quiet=False):
        """Run `devkit migration ARGV`, or migration/SCRIPT.py ARGV.

        KEEP lists repo files to copy into the transcript. QUIET drops stdout.
        Any other change to the clone is listed, then undone."""
        if script:
            cmd = [sys.executable, os.path.join(TOOLS, script + ".py")]
            label = script
        else:
            cmd = [sys.executable, ENTRY, "migration"]
            label = "devkit migration"
        res = subprocess.run(cmd + list(argv), cwd=self.game_repo, env=self.env,
                             capture_output=True, timeout=TIMEOUT)
        out = ["$ %s %s" % (label, " ".join(argv)), "exit %d" % res.returncode]
        for title, data in (("stdout", res.stdout), ("stderr", res.stderr)):
            text = data.decode("utf-8", "replace").rstrip("\n")
            # A failed command keeps its output, or the reason is lost.
            if text and (not quiet or res.returncode):
                out += ["--- %s" % title, text]
        changed = self.git("status", "--porcelain", "--untracked-files=all").splitlines()
        for line in changed:
            if line[3:] not in keep:
                out.append("--- unexpected change: %s" % line)
        for rel in keep:
            path = os.path.join(self.game_repo, rel)
            if not os.path.isfile(path):
                out.append("--- missing %s" % rel)
                continue
            with open(path, encoding="utf-8") as f:
                out += ["--- file %s" % rel, f.read().rstrip("\n")]
        self.git("checkout", "-q", ".")
        self.git("clean", "-qfd")
        self.log.append("\n".join(out))
        return res.stdout.decode("utf-8", "replace")

    def text(self):
        text = "\n\n".join(self.log) + "\n"
        for path, mark in ((self.game_repo, "<GAME_REPO>"), (self.tmp, "<TMP>"), (DEVKIT, "<DEVKIT>")):
            text = text.replace(path, mark)
        luanti = self.env.get("LUANTI_BIN")
        if luanti:
            text = text.replace(luanti, "<LUANTI_BIN>")
        # Temp folder suffixes differ per run.
        text = re.sub(r"<TMP>/[\w.]+?\.\w{6,8}\b", "<TMP>/<RUN>", text)
        text = re.sub(r"\b\d+(\.\d+)? seconds\b", "<N> seconds", text)
        # Server log times, ports and temp game dirs quoted by the probe report.
        text = re.sub(r"\b\d\d:\d\d:\d\d: ", "<TIME>: ", text)
        text = re.sub(r"\b127\.0\.0\.1:\d+", "127.0.0.1:<PORT>", text)
        text = re.sub(r"baked\.\w{6}/", "baked.<RUN>/", text)
        return "\n".join(line.rstrip() for line in text.split("\n"))


# ---------------------------------------------------------------- scenarios


def static(r):
    """The commands that need no server."""
    for words in (("manifest",), ("manifest", "--status"), ("manifest", "--todo"),
                  ("manifest", "--history"), ("manifest", "--index", "--check"),
                  ("manifest", "--ledger", "check"), ("manifest", "--baked-check")):
        r.run(*words)
    for old in ("registry_1.json", "registry_51.json"):
        r.run("manifest", "--diff", "%s/%s" % (DUMPS, old), "%s/registry_HEAD.json" % DUMPS)
    r.run("--stdout", script="dead_names")
    for name in ("aliases", "leftovers", "converters", "compat", "reports"):
        r.run("lint", name)
    r.run("check", "--keep-going", "--no-tests")


def craft_diff(r):
    head = "%s/registry_HEAD.json" % DUMPS
    r.run("%s/registry_51.json" % DUMPS, head, script="craft_diff")
    r.run(head, head, script="craft_diff")


def history_coverage(r):
    r.run(script="history_coverage", keep=(REPORTS + "/history_coverage.md",))


def legacy_tips(r):
    # There is no devkit command for this report.
    res = subprocess.run(["bash", os.path.join(TOOLS, "headless", "legacy_tips.sh"), r.game_repo],
                         cwd=r.game_repo, env=r.env, capture_output=True, text=True, timeout=TIMEOUT)
    out = ["$ legacy_tips.sh", "exit %d" % res.returncode]
    if res.returncode:
        out.append(res.stderr.rstrip("\n"))
    with open(os.path.join(r.game_repo, REPORTS, "legacy_tooltips.md"), encoding="utf-8") as f:
        out += ["--- file %s/legacy_tooltips.md" % REPORTS, f.read().rstrip("\n")]
    r.log.append("\n".join(out))


def load(r):
    out = os.path.join(r.tmp, "load")
    for setting in ("off", "on"):
        r.run("verify", "load", "extras", setting, out)
        r.run("verify", "load", "dump", setting, out)
        r.run("verify", "load", "replay", TAGS, setting, "3", out, quiet=True)
    r.run(out, "--date", DATE, script="load_report")


def probe(r):
    report = REPORTS + "/engine_probes.md"
    r.run("verify", "probe", "--refs", TAGS, r.game_repo, os.path.join(r.tmp, "probe"),
          keep=(report,), quiet=True)


SCENARIOS = (static, craft_diff, history_coverage, legacy_tips, load, probe)
SERVER = ("legacy_tips", "load", "probe")


# ---------------------------------------------------------------- main


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", required=True, help="Skyblock Zero clone")
    ap.add_argument("--only", help="comma list of: %s" % ", ".join(s.__name__ for s in SCENARIOS))
    ap.add_argument("--record", action="store_true", help="rewrite the expected files")
    args = ap.parse_args(argv)

    names = [s.__name__ for s in SCENARIOS]
    only = args.only.split(",") if args.only else names
    unknown = [n for n in only if n not in names]
    if unknown:
        ap.error("unknown scenario: %s" % ", ".join(unknown))
    game = os.path.abspath(args.game)
    if not os.path.isfile(os.path.join(game, "game.conf")):
        ap.error("not a game dir: %s" % game)
    if set(only) & set(SERVER) and not os.path.isfile(os.environ.get("LUANTI_BIN", "")):
        ap.error("set LUANTI_BIN, or pick scenarios with --only")

    pin = os.path.join(EXPECTED, "COMMIT")
    if os.path.isfile(pin):
        commit = golden.read(pin).strip()
    elif args.record:
        commit = subprocess.check_output(["git", "-C", game, "rev-parse", "HEAD"], text=True).strip()
    else:
        ap.error("nothing recorded yet: run with --record")

    bad = []
    for scenario in SCENARIOS:
        name = scenario.__name__
        if name not in only:
            continue
        with tempfile.TemporaryDirectory(prefix="golden_sbz_") as tmp:
            r = Run(game, commit, os.path.realpath(tmp))
            scenario(r)
            have = r.text()
        path = os.path.join(EXPECTED, name + ".txt")
        if args.record:
            os.makedirs(EXPECTED, exist_ok=True)
            for target, text in ((path, have), (pin, commit + "\n")):
                with open(target, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            print("Recorded %s." % name, flush=True)
            continue
        want = golden.read(path) if os.path.isfile(path) else ""
        want, have = golden.stale_wording(want), golden.stale_wording(have)
        if want == have:
            print("Clean: %s." % name, flush=True)
            continue
        bad.append(name)
        diff = list(difflib.unified_diff(want.splitlines(), have.splitlines(),
                                         "expected/" + name, "got/" + name, lineterm=""))
        print("\n".join(diff[:golden.DIFF_LINES]))
        if len(diff) > golden.DIFF_LINES:
            print("... %d more diff lines" % (len(diff) - golden.DIFF_LINES))
    if bad:
        print("DIFFERENT: %s" % ", ".join(bad))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
