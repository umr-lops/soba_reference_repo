"""Write ``tests/data/main_api.json``: the public names of the modules of ``main``.

Code written against ``main`` may import any of them, and ``test_main_api.py`` checks that the
working tree still has them all. Regenerate the file when ``main`` changes (a merge or a release),
never to make that test pass::

    git archive main src | tar -x -C <dir>
    pixi run python tests/make_main_api.py <dir>/src

A public name is one without a leading ``_`` that the module defines itself: imported modules
and objects defined in another module (``from pathlib import Path``) are left out, as are the
modules with no public name of their own.
"""

import json
import subprocess
import sys
from pathlib import Path

OUTPUT = Path(__file__).parent / "data" / "main_api.json"

# Run in a fresh interpreter, so that ``main``'s sources are imported rather than this checkout.
LISTER = r"""
import importlib, json, pkgutil, sys, types
sys.path.insert(0, sys.argv[1])
import soba_reference_repo as package
assert package.__file__.startswith(sys.argv[1]), f"imported {package.__file__}"
api = {}
for info in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
    module = importlib.import_module(info.name)
    names = sorted(name for name, value in vars(module).items()
                   if not name.startswith("_") and not isinstance(value, types.ModuleType)
                   and getattr(value, "__module__", info.name) == info.name)
    if names:
        api[info.name] = names
print(json.dumps(api))
"""


def main(argv=None) -> None:
    source = Path((argv or sys.argv[1:])[0]).resolve()
    if not (source / "soba_reference_repo" / "__init__.py").is_file():
        raise SystemExit(f"{source} has no soba_reference_repo package (give main's src folder)")
    listed = subprocess.run([sys.executable, "-c", LISTER, str(source)], check=True,
                            capture_output=True, text=True, cwd=source)
    api = json.loads(listed.stdout)
    OUTPUT.write_text(json.dumps(dict(sorted(api.items())), indent=1) + "\n")
    print(f"{OUTPUT}: {len(api)} modules, {sum(map(len, api.values()))} names")


if __name__ == "__main__":
    main()
