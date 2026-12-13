from pathlib import Path
import multiprocessing
import sys

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yanyi_app.server import run_app


if __name__ == "__main__":
    multiprocessing.freeze_support()
    run_app()
