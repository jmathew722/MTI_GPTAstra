"""Start demo.py from a terminal outside the Claude app.

The project's .venv points at a uv-installed Python under %APPDATA%. The Claude desktop app keeps
its own copy of AppData, so that Python exists only inside the app's container. Run this file with
that Python's real path and it loads the venv's packages, then runs demo.py with the same arguments:

    & "$env:LOCALAPPDATA\\Packages\\Claude_pzs8sxrjxfjjc\\LocalCache\\Roaming\\uv\\python\\cpython-3.13.13-windows-x86_64-none\\python.exe" run_demo_terminal.py --part MTC_PLATE --from <parts dir>
"""
import os
import runpy
import site
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV_SITE = HERE.parents[1] / "mti-2d-3d" / ".venv" / "Lib" / "site-packages"
if not VENV_SITE.exists():                       # running from the main checkout instead of the worktree
    VENV_SITE = HERE.parent / ".venv" / "Lib" / "site-packages"
site.addsitedir(str(VENV_SITE))                  # processes .pth files (pywin32 needs them)
os.environ.setdefault("PYTHONUTF8", "1")
# child processes (the CadQuery reference build) start from this bare Python too: hand them the packages
os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (str(VENV_SITE), os.environ.get("PYTHONPATH")) if p)
os.chdir(HERE)
sys.path.insert(0, str(HERE))
sys.argv = [str(HERE / "demo.py"), *sys.argv[1:]]
runpy.run_path(str(HERE / "demo.py"), run_name="__main__")
