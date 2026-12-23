"""Install the wheel of a dist folder in a clean virtual environment and run the package from it.

usage: python check_wheel.py [DIST_DIR]   (``pixi run -e build check-dist`` builds dist/ first)

The environment is a temporary folder, removed afterwards, and the commands run outside the
checkout: the wheel alone must hold the modules, the console scripts and the LaTeX assets.
"""

import subprocess
import sys
import tempfile
import venv
from pathlib import Path

# The assets are found in the installed package, not in the repo-root fallback of a checkout.
ASSETS = ("from soba_reference_repo.pdf_support import ASSET_DIR; "
          "assert (ASSET_DIR / 'latex').is_dir() and 'site-packages' in str(ASSET_DIR), ASSET_DIR")


def main(dist: str = "dist") -> None:
    wheels = sorted(Path(dist).glob("*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected one wheel in {dist}/, found {[w.name for w in wheels]}")
    with tempfile.TemporaryDirectory(prefix="wheel-check-") as folder:
        venv.create(folder, with_pip=True)
        bin_dir = Path(folder) / "bin"
        subprocess.run([bin_dir / "python", "-m", "pip", "install", "-q", wheels[0].resolve()],
                       check=True)
        subprocess.run([bin_dir / "soba_reference_repo", "--help"], check=True, cwd=folder)
        subprocess.run([bin_dir / "python", "-c", ASSETS], check=True, cwd=folder)
    print(f"{wheels[0].name}: installs, runs and ships its assets")


if __name__ == "__main__":
    main(*sys.argv[1:])
