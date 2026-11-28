"""Run a Python entry point (kikit, ibom) with kicad-setup's package folder first on the path.

    python launch.py <deps-dir> <module>:<function> [args...]

These are command-line runs, outside the KiCad GUI, so the package versions pip resolved together win over
any older copies bundled with KiCad. (Inside KiCad, the plugin loader appends the folder instead, so KiCad's
own packages stay in charge there.)
"""
import importlib
import os
import sys


def main():
    if len(sys.argv) < 3 or ":" not in sys.argv[2]:
        sys.exit(__doc__)
    deps, target = sys.argv[1], sys.argv[2]
    if deps not in sys.path:
        sys.path.insert(1 if sys.path and sys.path[0] == "" else 0, deps)
    module, func = target.split(":", 1)
    if module.startswith("InteractiveHtmlBom"):
        # command-line use: don't register the GUI plugin or require a display
        os.environ.setdefault("INTERACTIVE_HTML_BOM_CLI_MODE", "1")
        os.environ.setdefault("INTERACTIVE_HTML_BOM_NO_DISPLAY", "1")
    sys.argv = [target] + sys.argv[3:]
    sys.exit(getattr(importlib.import_module(module), func)())


if __name__ == "__main__":
    main()
