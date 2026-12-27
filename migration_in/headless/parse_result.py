#!/usr/bin/env python3
"""devkit's headless/parse_result.py, plus the `migrate` summary line.

    parse_result.py RESULT.json|WORLD_DIR [--suite NAME] [--json]

Arguments, output and exit status are devkit's; 2 also when devkit is not found.
"""

import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import external_devkit  # noqa: E402
import paths  # noqa: E402


def with_migrate(summary):
    """Wrap SUMMARY to add the `migrate` line before the log and error lines."""
    def wrapped(data):
        lines = summary(data).split("\n")
        migrate = data["results"].get("migrate")
        if migrate:
            at = next((i for i, ln in enumerate(lines) if ln.startswith(("log: ", "suite error: "))), len(lines))
            pairs = sorted(migrate.items())
            lines.insert(at, "migrate: %s" % ", ".join("%s=%s" % kv for kv in pairs if kv[0] != "line"))
        return "\n".join(lines)
    return wrapped


def load_devkit_parser():
    path = os.path.join(external_devkit.locate(paths.load()), external_devkit.PARSER)
    spec = importlib.util.spec_from_file_location("devkit_parse_result", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    if external_devkit.require("parse_result.py", external_devkit.PARSER):
        sys.exit(2)
    try:
        parser = load_devkit_parser()
    except (external_devkit.NotFound, OSError, ValueError) as err:
        print("parse_result.py: tool error: %s" % err, file=sys.stderr)
        sys.exit(2)
    parser.summary = with_migrate(parser.summary)
    parser.main()


if __name__ == "__main__":
    main()
