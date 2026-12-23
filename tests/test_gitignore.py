""".gitignore: the macOS/Windows patterns match what they name.

Run: python3 tests/test_gitignore.py
"""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(HERE)


class GitignoreTest(unittest.TestCase):
    def test_system_files_are_ignored(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = tmp.name
        shutil.copy(os.path.join(TOOLS_DIR, ".gitignore"), repo)

        # Keep the user's own Git settings and excludes out of the result.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

        def git(*args):
            return subprocess.run(
                ["git", "-c", "core.excludesFile=" + os.devnull, *args],
                cwd=repo, env=env, capture_output=True, text=True)

        self.assertEqual(git("init", "-q", "--template=").returncode, 0)
        os.mkdir(os.path.join(repo, "__MACOSX"))

        cases = {
            ".DS_Store": ".DS_Store",
            "Thumbs.db": "Thumbs.db",
            "._x": "._*",
            "__MACOSX/": "__MACOSX/",
        }
        for path, pattern in cases.items():
            with self.subTest(path=path):
                out = git("check-ignore", "-v", path).stdout
                self.assertRegex(out, r"^\.gitignore:\d+:")
                self.assertTrue(out.endswith(f":{pattern}\t{path}\n"), out)


if __name__ == "__main__":
    unittest.main()
