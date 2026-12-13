import os
import sys

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

if getattr(sys, "frozen", False):
    os.chdir(os.path.dirname(sys.executable))
    # This desktop release omits the optional infinite-canvas service.
    os.environ["YANYI_ENABLE_CANVAS"] = "0"

    # Windowed builds have no console streams; retain startup diagnostics locally.
    _log_dir = os.path.join(os.path.dirname(sys.executable), "data", "logs")
    try:
        os.makedirs(_log_dir, exist_ok=True)
        _startup_log = open(os.path.join(_log_dir, "desktop.log"), "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = _startup_log
        if sys.stderr is None:
            sys.stderr = _startup_log
    except OSError:
        pass

    # P0-2: 把随包 ffmpeg/ffprobe 所在目录注入 PATH，
    # 使 shutil.which("ffmpeg") 在客户机（未装 ffmpeg）上也能命中。
    _internal = os.path.join(os.path.dirname(sys.executable), "_internal", "bin")
    _flat = os.path.join(os.path.dirname(sys.executable), "bin")
    for _d in (_internal, _flat):
        if os.path.isdir(_d) and _d not in os.environ.get("PATH", ""):
            os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")

