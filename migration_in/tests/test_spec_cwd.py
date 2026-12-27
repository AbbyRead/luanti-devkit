"""The busted specs find their sources when run from inside the checkout."""
import os
import shutil
import subprocess
import unittest

CHECKOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BUSTED = os.environ.get("BUSTED") or "busted"


@unittest.skipUnless(shutil.which(BUSTED), "busted not on PATH (. lua-toolchain env.sh)")
class SpecCwd(unittest.TestCase):
    def test_from_checkout_root(self):
        # A bare `spec/x_spec.lua` source has no slash before `spec`.
        for target in ("spec", "./spec"):
            with self.subTest(target=target):
                res = subprocess.run([BUSTED, target], cwd=CHECKOUT, capture_output=True, text=True, timeout=240)
                self.assertEqual(res.returncode, 0, res.stdout[-3000:] + res.stderr[-1000:])


if __name__ == "__main__":
    unittest.main()
