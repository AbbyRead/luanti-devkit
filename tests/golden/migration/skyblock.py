#!/usr/bin/env python3
"""Record or compare the migration tools' output on Skyblock Zero.

    SBZ_GAME=<game repo> LUANTI_BIN=<luantiserver> python3 tests/golden/migration/skyblock.py
        [--record] [--work DIR] [--budget SEC] [--jobs N]

The game is cloned at GAME_COMMIT with its own mods/migrate, so only the tools
here and the engine vary. Needs luajit, busted and dkjson (lua-toolchain
env.sh) and Luanti 5.18.0.

A full run takes about 40 minutes on one CPU. Where one call is capped, pass
--work and --budget and repeat until the exit status is not 3: finished steps
stay in DIR. Use a new DIR for a new run; old results are not rebuilt.

Exit: 0 clean (or recorded), 1 differences, 2 a step failed, 3 budget ran out.
"""

import argparse
import difflib
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import golden  # noqa: E402

DEVKIT = golden.DEVKIT
EXPECTED = os.path.join(HERE, "expected_skyblock")
GAME_COMMIT = "35b447c783fa8a5f89398302be44355563697dfc"
DATE = "2026-01-01"
RELOADS = 3
PORT = 31000
# Seconds one batch of parallel server jobs needs, for --budget.
LOAD_BATCH = 110
PROBE_BATCH = 240
DIFF_LINES = 40

CRAFT_PAIRS = (("1", "HEAD"), ("44", "45"), ("50", "51"), ("51", "HEAD"), ("HEAD", "HEAD"))


class Failed(Exception):
    pass


class OutOfTime(Exception):
    pass


class Run:
    def __init__(self, source, work, budget, jobs):
        self.work = os.path.realpath(work)
        self.game = os.path.join(self.work, "game")
        self.out = os.path.join(self.work, "out")
        self.budget = budget
        self.jobs = jobs
        self.start = time.time()
        os.makedirs(self.out, exist_ok=True)
        os.makedirs(os.path.join(self.work, "tmp"), exist_ok=True)
        self.clone(source)

    # ------------------------------------------------------------ helpers

    def clone(self, source):
        if os.path.isfile(self.path(self.work, "cloned")):
            return
        shutil.rmtree(self.game, ignore_errors=True)
        self.git(None, "clone", "-q", "--no-checkout", os.path.abspath(source), self.game)
        self.git(self.game, "checkout", "-q", "--detach", GAME_COMMIT)
        # Extra tags in the source would show up in the output.
        for tag in self.git(self.game, "tag").split():
            if not re.fullmatch(r"[0-9.]+", tag):
                self.git(self.game, "tag", "-d", tag)
        self.write(self.path(self.work, "cloned"), GAME_COMMIT + "\n")

    @staticmethod
    def path(*parts):
        return os.path.join(*parts)

    @staticmethod
    def write(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(path + ".part", path)

    @staticmethod
    def git(repo, *args):
        cmd = ["git"] + (["-C", repo] if repo else []) + list(args)
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

    def env(self, **extra):
        env = golden.clean_env()
        env["DEVKIT_CACHE"] = self.path(self.work, "cache")
        if os.environ.get("LUANTI_BIN"):
            env["LUANTI_BIN"] = os.environ["LUANTI_BIN"]
        env.update(extra)
        return env

    def left(self):
        return None if self.budget is None else self.budget - (time.time() - self.start)

    def need(self, seconds):
        if self.budget is not None and self.left() < seconds:
            raise OutOfTime()

    def normalize(self, text):
        text = text.replace(self.game, "<GAME_REPO>").replace(self.work, "<WORK>").replace(DEVKIT, "<DEVKIT>")
        text = re.sub(r"\bin \d+\.\d+s\b", "in <T>s", text)
        # Server log lines quoted as evidence carry the clock and the job's port.
        text = re.sub(r"\b\d\d:\d\d:\d\d: (?=[A-Z]+\[)", "<TIME>: ", text)
        text = re.sub(r"\b127\.0\.0\.1:\d+", "127.0.0.1:<PORT>", text)
        # probe.sh bakes its games in a mktemp folder; engine errors cut the path short.
        text = re.sub(r"(robe_baked)\.[A-Za-z0-9]{6}/", r"\1.<TMP>/", text)
        return re.sub(r": \d+\.\d+ seconds", ": <T> seconds", text)

    def has(self, name):
        return os.path.isfile(self.path(self.out, name))

    def save(self, name, text):
        self.write(self.path(self.out, name), self.normalize(text))

    def restore(self):
        self.git(self.game, "checkout", "-q", "--", ".")
        self.git(self.game, "clean", "-qfd")

    def transcript(self, argv, label, ok=(0, 1)):
        """One command in the clone as `$ label`, its exit status, output and file changes."""
        before = golden.snapshot(self.game)
        res = subprocess.run(argv, cwd=self.game, env=self.env(), capture_output=True, timeout=240)
        after = golden.snapshot(self.game)
        out = ["$ " + label, "exit %d" % res.returncode]
        for title, data in (("stdout", res.stdout), ("stderr", res.stderr)):
            if data:
                out += ["--- " + title, data.decode("utf-8", "replace").rstrip("\n")]
        for rel in sorted(set(before) | set(after)):
            if before.get(rel) != after.get(rel):
                out.append("--- %s %s" % ("removed" if rel not in after else "wrote", rel))
        self.restore()
        if res.returncode not in ok:
            raise Failed("\n".join(out[:2] + out[-40:]))
        return "\n".join(out)

    def devkit(self, *words):
        argv = [sys.executable, self.path(DEVKIT, "devkit.py"), "migration", "--game-repo", self.game]
        return self.transcript(argv + list(words), "devkit migration " + " ".join(words))

    def tool(self, name, *words):
        argv = [sys.executable, self.path(DEVKIT, "migration", name + ".py")]
        return self.transcript(argv + list(words), " ".join((name,) + words))

    # ------------------------------------------------------------ static steps

    def static(self):
        dump = "util/migration/dumps/registry_%s.json"
        steps = {
            "manifest.txt": lambda: [
                self.devkit("manifest"),
                self.devkit("manifest", "--status"),
                self.devkit("manifest", "--todo"),
                self.devkit("manifest", "--ledger", "check"),
                self.devkit("manifest", "--baked-check"),
                self.devkit("manifest", "--index", "--check"),
                self.devkit("manifest", "--diff", dump % "51", dump % "HEAD"),
            ],
            "history_names.txt": lambda: [
                self.devkit("manifest", "--history"),
                self.tool("dead_names", "--game-repo", ".", "--dumps", "util/migration/dumps", "--stdout"),
            ],
            "lint.txt": lambda: [
                self.devkit("lint", word) for word in ("aliases", "leftovers", "converters", "compat", "reports")
            ],
            "check.txt": lambda: [self.devkit("check", "--keep-going")],
            "craft_diff.txt": lambda: [
                self.tool("craft_diff", dump % a, dump % b) for a, b in CRAFT_PAIRS
            ],
        }
        for name, make in steps.items():
            if not self.has(name):
                self.need(60)
                self.save(name, "\n\n".join(make()) + "\n")
        if not self.has("history_coverage.md"):
            self.need(30)
            argv = [sys.executable, self.path(DEVKIT, "migration", "history_coverage.py")]
            res = subprocess.run(argv, cwd=self.game, env=self.env(), capture_output=True, text=True, timeout=120)
            if res.returncode != 0:
                raise Failed(res.stdout + res.stderr)
            self.save("history_coverage.md", self.read(self.path(self.game, "util/migration/reports/history_coverage.md")))
            self.restore()

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    # ------------------------------------------------------------ server steps

    def tags(self):
        return sorted(self.git(self.game, "tag").split(), key=lambda t: [int(p) for p in t.split(".")])

    def worlds(self):
        mark = self.path(self.work, "worlds.done")
        if os.path.isfile(mark):
            return
        self.need(90)
        argv = [sys.executable, self.path(DEVKIT, "devkit.py"), "--game-repo", self.game,
                "fixture", "--all-tags", "--jobs", "2"]
        if self.budget is not None:
            argv += ["--budget", str(int(self.left() - 60))]
        res = subprocess.run(argv, cwd=self.game, env=self.env(), capture_output=True, text=True)
        text = res.stdout + res.stderr
        if "left by --budget" in text:
            raise OutOfTime()
        if res.returncode != 0:
            raise Failed(text[-3000:])
        summary = [line for line in text.splitlines() if " refs: " in line]
        self.save("worlds.txt", "\n".join(summary) + "\n")
        self.write(mark, "")

    def batches(self, jobs, seconds):
        """Run JOBS [(name, argv, env, collect)] a batch at a time; collect(dir, rc, log) saves."""
        todo = [j for j in jobs if not os.path.isfile(self.path(self.work, "done", j[0]))]
        for start in range(0, len(todo), self.jobs):
            self.need(seconds)
            running = []
            for n, (name, argv, env, collect) in enumerate(todo[start : start + self.jobs]):
                folder = self.path(self.work, "jobs", name)
                shutil.rmtree(folder, ignore_errors=True)
                os.makedirs(self.path(folder, "tmp"))
                log = open(self.path(folder, "log"), "w")
                full = self.env(TMPDIR=self.path(folder, "tmp"), MIGRATE_HEADLESS_PORT=str(PORT + n), **env)
                proc = subprocess.Popen([a.replace("{dir}", folder) for a in argv], cwd=self.game,
                                        env=full, stdout=log, stderr=subprocess.STDOUT)
                running.append((name, folder, proc, log, collect))
            bad = []
            for name, folder, proc, log, collect in running:
                rc = proc.wait()
                log.close()
                try:
                    collect(folder, rc, self.read(self.path(folder, "log")))
                except (Failed, OSError) as err:
                    bad.append("%s (exit %d): %s\n%s" % (name, rc, err, self.read(self.path(folder, "log"))[-2000:]))
                    continue
                self.write(self.path(self.work, "done", name), "")
                shutil.rmtree(folder, ignore_errors=True)
            if bad:
                raise Failed("\n".join(bad))

    def load(self):
        if self.has("load_report.md"):
            return
        script = self.path(DEVKIT, "migration", "headless", "load.sh")
        results = self.path(self.work, "load")
        os.makedirs(results, exist_ok=True)

        def take(item, want_rc=0):
            def collect(folder, rc, log):
                if rc != want_rc:
                    raise Failed("unexpected exit")
                target = self.path(results, item)
                shutil.rmtree(target, ignore_errors=True)
                shutil.move(self.path(folder, "res", item), target)

            return collect

        jobs = []
        for setting in ("off", "on"):
            for tag in self.tags():
                argv = ["bash", script, "replay", tag, setting, str(RELOADS), "{dir}/res"]
                jobs.append(("load_%s_%s" % (tag, setting), argv, {}, take("%s_%s" % (tag, setting))))
            for mode in ("extras", "dump"):
                argv = ["bash", script, mode, setting, "{dir}/res"]
                jobs.append(("load_%s_%s" % (mode, setting), argv, {}, take("%s_%s.json" % (mode, setting))))
        self.batches(jobs, LOAD_BATCH)
        argv = [sys.executable, self.path(DEVKIT, "migration", "load_report.py"), results, "--date", DATE]
        res = subprocess.run(argv, cwd=self.game, env=self.env(), capture_output=True, text=True, timeout=120)
        if res.returncode not in (0, 1):
            raise Failed(res.stdout + res.stderr)
        self.save("load_report.md", res.stdout)
        self.save("load_status.txt", "load_report exit %d\n" % res.returncode)

    def probe(self):
        if self.has("engine_probes.md"):
            return
        script = self.path(DEVKIT, "migration", "headless", "probe.sh")
        results = self.path(self.work, "probe")
        os.makedirs(results, exist_ok=True)
        tags = self.tags()

        def take(first):
            def collect(folder, rc, log):
                if rc != 0:
                    raise Failed("probe.sh failed")
                for path in glob.glob(self.path(folder, "res", "*.json")):
                    # The synthetic and baked runs repeat in every part: keep one set.
                    if first or os.path.basename(path).startswith("replay_"):
                        shutil.copy(path, results)

            return collect

        jobs = []
        for part in range(self.jobs):
            refs = ",".join(tags[part :: self.jobs])
            if refs:
                argv = ["bash", script, "--refs", refs, self.game, "{dir}/res"]
                jobs.append(("probe_%d_of_%d" % (part, self.jobs), argv,
                             {"REPORT": "%s/probe_part.md" % self.path(self.work, "tmp")}, take(part == 0)))
        self.batches(jobs, PROBE_BATCH)
        report = self.path(self.work, "tmp", "engine_probes.md")
        argv = [sys.executable, self.path(DEVKIT, "migration", "probe_report.py"), results,
                "--game", self.game, "--out", report]
        res = subprocess.run(argv, cwd=self.game, env=self.env(), capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            raise Failed(res.stdout + res.stderr)
        self.save("engine_probes.md", self.read(report))

    def legacy_tips(self):
        if self.has("legacy_tooltips.md"):
            return
        self.need(60)
        script = self.path(DEVKIT, "migration", "headless", "legacy_tips.sh")
        res = subprocess.run(["bash", script, self.game], cwd=self.game, env=self.env(),
                             capture_output=True, text=True, timeout=240)
        if res.returncode != 0:
            raise Failed(res.stdout + res.stderr)
        self.save("legacy_tooltips.md", self.read(self.path(self.game, "util/migration/reports/legacy_tooltips.md")))
        self.restore()


def compare(out, record):
    got = {n: Run.read(os.path.join(out, n)) for n in sorted(os.listdir(out))}
    old = set(os.listdir(EXPECTED)) if os.path.isdir(EXPECTED) else set()
    if record:
        os.makedirs(EXPECTED, exist_ok=True)
        for name in old - set(got):
            os.remove(os.path.join(EXPECTED, name))
        for name, text in got.items():
            Run.write(os.path.join(EXPECTED, name), text)
        print("Recorded %d files." % len(got))
        return 0
    bad = []
    for name in sorted(old | set(got)):
        want = Run.read(os.path.join(EXPECTED, name)) if name in old else ""
        have = got.get(name, "")
        want, have = golden.stale_wording(want), golden.stale_wording(have)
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
    print("Clean: %d files." % len(got))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", action="store_true", help="rewrite expected_skyblock/ instead of comparing")
    ap.add_argument("--work", help="keep the clone and results here (default: a temp dir)")
    ap.add_argument("--budget", type=int, metavar="SEC", help="start nothing that would pass SEC; needs --work")
    ap.add_argument("--jobs", type=int, default=8, help="server jobs at a time (default 8)")
    args = ap.parse_args(argv)
    if args.budget is not None and not args.work:
        ap.error("--budget needs --work")
    game = os.environ.get("SBZ_GAME")
    if not game or not os.path.isdir(os.path.join(game, ".git")):
        sys.stderr.write("skyblock: set SBZ_GAME to a Skyblock Zero repo\n")
        return 2
    missing = [t for t in ("luajit", "busted") if not shutil.which(t)]
    if missing or not os.environ.get("LUANTI_BIN"):
        sys.stderr.write("skyblock: need LUANTI_BIN, luajit and busted\n")
        return 2
    work = args.work or tempfile.mkdtemp(prefix="golden_sbz_")
    try:
        run = Run(game, work, args.budget, args.jobs)
        run.static()
        run.worlds()
        run.load()
        run.probe()
        run.legacy_tips()
    except OutOfTime:
        print("Budget reached; run again with --work %s" % work)
        return 3
    except (Failed, subprocess.SubprocessError) as err:
        sys.stderr.write("skyblock: step failed\n%s\n" % err)
        return 2
    status = compare(run.out, args.record)
    if not args.work:
        shutil.rmtree(work, ignore_errors=True)
    return status


if __name__ == "__main__":
    sys.exit(main())
