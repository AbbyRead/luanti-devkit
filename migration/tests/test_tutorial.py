"""Replay mods/migrate/docs/TUTORIAL.md in a temp sandbox and compare the shown output.

Run: python3 mods/migrate/tools/tests/test_tutorial.py

Every ```sh fence runs in one bash session from the repo root, with the sandbox
path swapped for a temp dir. A ```text fence right after it must match the
output. Fences marked `illustrative` and ones that run `migrate check` (real repo)
are skipped.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import frontdoor  # noqa: E402
import manifest  # noqa: E402
import devroot  # noqa: E402
import modsrc  # noqa: E402
import hostgame  # noqa: E402

ROOT = hostgame.ROOT
TOOLS = os.path.dirname(HERE)
DOC = os.path.join(modsrc.PATH, "docs", "TUTORIAL.md")
FIXTURE = os.path.join(HERE, "tutorial_repo")
SB = "/tmp/migrate_tutorial"
FENCE = re.compile(r"^[ ]*```(\S*)[ ]*(\S*)\n(.*?)^[ ]*```[ ]*$", re.M | re.S)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def fences():
    """[(lang, flag, body)] in document order, indentation removed."""
    out = []
    for m in FENCE.finditer(read(DOC)):
        body = m.group(3)
        indent = min((len(l) - len(l.lstrip()) for l in body.splitlines() if l.strip()), default=0)
        body = "\n".join(l[indent:] for l in body.splitlines())
        out.append((m.group(1), m.group(2), body + "\n"))
    return out


# TUTORIAL.md still shows the old command names in printed hints.
RENAMED_HINTS = {
    "devkit migration manifest --why NAME": "migrate why NAME",
    "devkit migration manifest --add:": "migrate add:",
}


def norm(text, sandbox):
    for printed, shown in RENAMED_HINTS.items():
        text = text.replace(printed, shown)
    return [l.rstrip() for l in text.replace(sandbox, SB).strip().splitlines()]


@modsrc.needs_mod
class TutorialTest(unittest.TestCase):
    def test_ascii_only(self):
        read(DOC).encode("ascii")

    def test_fixture_is_isolated(self):
        self.assertFalse(os.path.exists(os.path.join(FIXTURE, "mods", "tutorial_lamps", "migrations.lua")))
        found = [m.source for m in manifest.find_manifests(ROOT)]
        self.assertEqual([p for p in found if "tutorial" in p], [])

    def test_replay(self):
        blocks = fences()
        runnable = []  # (index into blocks, script)
        for i, (lang, flag, body) in enumerate(blocks):
            if lang == "sh" and flag != "illustrative" and "migrate check" not in body and "git status" not in body:
                runnable.append((i, body))
        self.assertGreater(len(runnable), 8)
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = os.path.join(tmp, "migrate_tutorial")
            parts = []
            for n, (_, body) in enumerate(runnable):
                parts.append("echo '@@%d'\n%s" % (n, body.replace(SB, sandbox)))
            # A repo root holding mods/migrate, with these tools as its tools/.
            cwd = os.path.join(tmp, "repo")
            mod = os.path.join(cwd, "mods", "migrate")
            skip = shutil.ignore_patterns(".git", "__pycache__")
            shutil.copytree(modsrc.SRC, mod, ignore=shutil.ignore_patterns(".git", "__pycache__", "tools"))
            shutil.copytree(TOOLS, os.path.join(mod, "tools"), ignore=skip)
            # TUTORIAL.md still calls the removed front door.
            door = os.path.join(mod, "tools", "migrate")
            with open(door, "w") as f:
                f.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, frontdoor.__file__))
            os.chmod(door, 0o755)
            # devroot.py imports these from the folder above the tools.
            for name in ("paths.py", "repostamp.py"):
                shutil.copy(os.path.join(devroot.DEVKIT, name), mod)
            res = subprocess.run(["bash", "-c", "\n".join(parts)], cwd=cwd, capture_output=True, text=True, timeout=120)
            outs = re.split(r"^@@(\d+)$", res.stdout, flags=re.M)
            got = {int(outs[k]): outs[k + 1] for k in range(1, len(outs) - 1, 2)}
            checked = 0
            for n, (i, _) in enumerate(runnable):
                nxt = blocks[i + 1] if i + 1 < len(blocks) else None
                if nxt and nxt[0] == "text":
                    self.assertEqual(norm(got[n], sandbox), norm(nxt[2], sandbox), "block %d: %s" % (n, runnable[n][1]))
                    checked += 1
            self.assertGreaterEqual(checked, 9)
            self.assertFalse(os.path.exists(sandbox), "tutorial cleanup step did not remove the sandbox")

    @hostgame.needs_host
    def test_commands_exist(self):
        text = read(DOC)
        for path in set(re.findall(r"util/migration/[\w/.]+\.(?:py|md|sh)", text)):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)
        for path in set(re.findall(r"`(?:\.\./)?(docs/[\w/.]+|mods/[\w/.]+README\.md)`", text)):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)) or "tutorial" in path, path)


if __name__ == "__main__":
    unittest.main()
