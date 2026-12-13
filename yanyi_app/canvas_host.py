"""本机拉起 infinite-canvas（Go API + Next），嵌进砚译画布模块。"""

from __future__ import annotations

import atexit
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlparse
from pathlib import Path
from typing import Any

from .paths import app_dir, resource_dir

API_PORT_START = 18080
WEB_PORT_START = 13000
CREATE_NO_WINDOW = 0x08000000

_lock = threading.RLock()
_worker: threading.Thread | None = None
_api_proc: subprocess.Popen[bytes] | None = None
_web_proc: subprocess.Popen[bytes] | None = None
_state: dict[str, Any] = {
    "ready": False,
    "phase": "idle",
    "message": "",
    "error": "",
    "url": "",
    "api_port": 0,
    "web_port": 0,
}


def source_dir() -> Path:
    for candidate in (
        resource_dir() / "vendor" / "infinite-canvas",
        app_dir() / "vendor" / "infinite-canvas",
        Path(__file__).resolve().parent.parent / "vendor" / "infinite-canvas",
    ):
        if (candidate / "go.mod").is_file() and (candidate / "web" / "package.json").is_file():
            return candidate
    return resource_dir() / "vendor" / "infinite-canvas"


def data_dir() -> Path:
    path = app_dir() / "data" / "infinite-canvas"
    path.mkdir(parents=True, exist_ok=True)
    (path / "logs").mkdir(parents=True, exist_ok=True)
    return path


def bridge_file() -> Path:
    return data_dir() / "yanyi-bridge.json"


def status() -> dict[str, Any]:
    with _lock:
        url = str(_state.get("url") or "")
        api_port = int(_state.get("api_port") or 0)
        web_port = int(_state.get("web_port") or 0)
    if not api_port or not web_port:
        remembered = _remembered_ports()
        if remembered:
            api_port = api_port or int(remembered.get("api_port") or 0)
            web_port = web_port or int(remembered.get("web_port") or 0)
            url = url or str(remembered.get("url") or "")
    web_ok = _web_ok(web_port)
    api_ok = _api_ok(api_port)
    if not web_ok or not api_ok:
        recovered = _peek_running()
        if recovered:
            url = str(recovered.get("url") or url)
            api_port = int(recovered.get("api_port") or api_port)
            web_port = int(recovered.get("web_port") or web_port)
            web_ok = _web_ok(web_port)
            api_ok = _api_ok(api_port)
        if not web_ok:
            for port in (WEB_PORT_START, WEB_PORT_START + 1, WEB_PORT_START + 2):
                if _web_ok(port):
                    web_port = port
                    url = f"http://127.0.0.1:{web_port}"
                    web_ok = True
                    break
        if not api_ok:
            for port in (API_PORT_START, API_PORT_START + 1, API_PORT_START + 2):
                if _api_ok(port):
                    api_port = port
                    api_ok = True
                    break
    if web_ok and web_port and not url:
        url = f"http://127.0.0.1:{web_port}"
    with _lock:
        ready = bool(web_ok and api_ok)
        stale_ready_text = _state["message"] == "无限画布已就绪"
        if ready:
            message = "无限画布已就绪"
        elif _state["error"]:
            message = _state["error"]
        elif _state["message"] and not stale_ready_text:
            message = _state["message"]
        elif _worker and _worker.is_alive():
            message = "正在启动无限画布"
        else:
            message = "尚未启动"
        if ready:
            _state["ready"] = True
            _state["phase"] = "ready"
            _state["error"] = ""
            _state["message"] = message
            _state["url"] = url
            _state["api_port"] = api_port
            _state["web_port"] = web_port
            _remember_ports(api_port, web_port, url)
        elif _state["ready"] and not ready:
            _state["ready"] = False
        row = {
            "ok": not _state["error"],
            "ready": ready,
            "phase": _state["phase"] if not ready else "ready",
            "message": message,
            "error": _state["error"],
            "url": url if web_ok else "",
            "api_port": api_port if api_ok else 0,
            "web_port": web_port if web_ok else 0,
            "source": str(source_dir()),
        }
        if _state["error"]:
            row["ok"] = False
        return row


def ensure_started() -> dict[str, Any]:
    global _worker
    current = status()
    if current["ready"]:
        return current
    write_bridge()
    with _lock:
        worker_alive = _worker is not None and _worker.is_alive()
    if not worker_alive:
        adopted = _adopt_running()
        if adopted and adopted.get("ready"):
            return adopted
        with _lock:
            if _state["error"] and _state["phase"] == "error" and not (_worker and _worker.is_alive()):
                _state["error"] = ""
                _state["phase"] = "starting"
                _state["message"] = "正在重新启动无限画布"
            if _worker is None or not _worker.is_alive():
                _set(phase="starting", message="正在启动无限画布", error="", ready=False)
                _worker = threading.Thread(target=_run_start, name="infinite-canvas-host", daemon=True)
                _worker.start()
    return status()


def stop() -> None:
    global _api_proc, _web_proc
    with _lock:
        _kill(_web_proc)
        _kill(_api_proc)
        _web_proc = None
        _api_proc = None
        _state["ready"] = False
        _state["url"] = ""
        if _state["phase"] != "error":
            _state["phase"] = "idle"
            _state["message"] = ""


def write_bridge() -> Path:
    path = bridge_file()
    payload: dict[str, Any] = {
        "theme": "light",
        "provider": "",
        "baseUrl": "https://api.apimart.ai",
        "apiKey": "",
        "imageModel": "",
        "videoModel": "",
        "textModel": "",
        "models": [],
        "imageModels": [],
        "videoModels": [],
        "textModels": [],
        "confirmed": False,
        "catalog": [],
        "catalog_version": "",
        "pricing_version": "",
        "providers": [],
    }
    try:
        from .canvas import store
        from .canvas import youkou

        apimart = store.load_apimart()
        apimart_public = store.public_apimart()
        apimart_models = apimart.get("models") if isinstance(apimart.get("models"), dict) else {}
        apimart_key = str(apimart.get("api_key") or "").strip()
        if apimart_key:
            image_models = list(apimart_public.get("image_models") or [])
            video_models = list(apimart_public.get("video_models") or [])
            text_models = list(apimart_public.get("text_models") or [])
            payload["providers"].append({
                "id": "apimart",
                "protocol": "apimart",
                "name": "Apimart",
                "baseUrl": str(apimart.get("base_url") or "https://api.apimart.ai").strip().rstrip("/"),
                "apiKey": apimart_key,
                "imageModel": str(apimart_models.get("image") or ""),
                "videoModel": str(apimart_models.get("video") or ""),
                "textModel": str(apimart_models.get("text") or ""),
                "imageModels": image_models,
                "videoModels": video_models,
                "textModels": text_models,
            })

        gateway = store.load_gateway()
        catalog = store.load_catalog_cache()
        models = gateway.get("models") if isinstance(gateway.get("models"), dict) else {}
        confirmed = bool(gateway.get("confirmed"))
        youkou_key = str(gateway.get("api_key") or os.environ.get("NEW_API_KEY") or "").strip()
        youkou_base = youkou.normalize_base_url(str(gateway.get("base_url") or "https://youkou.cc/v1"))
        youkou_row: dict[str, Any] = {
            "id": "youkou",
            "protocol": "youkou",
            "name": "youkou",
            "baseUrl": youkou_base,
            "apiKey": youkou_key,
            "confirmed": confirmed,
            "catalog_version": str(catalog.get("catalog_version") or ""),
            "pricing_version": str(catalog.get("pricing_version") or ""),
            "imageModel": "",
            "videoModel": "",
            "textModel": "",
            "imageModels": [],
            "videoModels": [],
            "textModels": [],
            "models": [],
            "catalog": [],
        }
        if confirmed and youkou_key:
            selected = []
            compact = []
            for kind, key_name in (("image", "imageModel"), ("video", "videoModel"), ("text", "textModel")):
                model_id = str(models.get(kind) or "").strip()
                youkou_row[key_name] = model_id
                if not model_id:
                    continue
                selected.append(model_id)
                youkou_row[f"{kind}Models"] = [model_id]
                try:
                    compact.append(youkou.model_row(catalog, model_id))
                except Exception:
                    youkou_row[key_name] = ""
                    youkou_row[f"{kind}Models"] = []
            youkou_row["models"] = [item for item in selected if item]
            youkou_row["catalog"] = compact
        if youkou_key:
            payload["providers"].append(youkou_row)
            payload["catalog"] = youkou_row.get("catalog") or []
            payload["catalog_version"] = youkou_row.get("catalog_version") or ""
            payload["pricing_version"] = youkou_row.get("pricing_version") or ""
            payload["confirmed"] = confirmed

        primary = None
        for item in payload["providers"]:
            if item.get("protocol") == "apimart":
                primary = item
                break
        if primary is None and payload["providers"]:
            primary = payload["providers"][0]
        if primary:
            payload["provider"] = str(primary.get("protocol") or "")
            payload["baseUrl"] = str(primary.get("baseUrl") or payload["baseUrl"])
            payload["apiKey"] = str(primary.get("apiKey") or "")
            payload["imageModel"] = str(primary.get("imageModel") or "")
            payload["videoModel"] = str(primary.get("videoModel") or "")
            payload["textModel"] = str(primary.get("textModel") or "")
            payload["imageModels"] = list(primary.get("imageModels") or [])
            payload["videoModels"] = list(primary.get("videoModels") or [])
            payload["textModels"] = list(primary.get("textModels") or [])
            payload["models"] = [item for item in (
                payload["imageModel"],
                payload["videoModel"],
                payload["textModel"],
            ) if item]
    except Exception:
        pass
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _set(**kwargs: Any) -> None:
    with _lock:
        _state.update(kwargs)


def _run_start() -> None:
    try:
        adopted = _adopt_running()
        if adopted and adopted.get("ready"):
            return
        root = source_dir()
        if not (root / "go.mod").is_file():
            raise RuntimeError("未找到无限画布源码。请确认 vendor/infinite-canvas 存在。")
        write_bridge()
        found = _peek_running() or {}
        api_port = int(found.get("api_port") or 0)
        web_port = int(found.get("web_port") or 0)
        if not api_port:
            api_port = _free_port(API_PORT_START)
        if not web_port:
            web_port = _free_port(WEB_PORT_START)
        _set(phase="prepare", message="正在准备无限画布", error="", ready=False, api_port=api_port, web_port=web_port)
        if not _api_ok(api_port):
            exe = _ensure_api_binary(root)
            _start_api(root, exe, api_port)
        if not _web_ok(web_port):
            _ensure_web_packages(root)
            built = _ensure_web_build(root)
            web_port = _start_web(root, web_port, api_port, production=built)
        url = f"http://127.0.0.1:{web_port}"
        _set(ready=True, phase="ready", message="无限画布已就绪", url=url, api_port=api_port, web_port=web_port, error="")
        _remember_ports(api_port, web_port, url)
    except Exception as exc:
        _set(ready=False, phase="error", error=str(exc), message=str(exc), url="")
        stop()


def _ensure_api_binary(root: Path) -> Path:
    exe = root / "bin" / ("infinite-canvas.exe" if os.name == "nt" else "infinite-canvas")
    if exe.is_file() and exe.stat().st_size > 1024:
        return exe
    go = _which("go")
    if not go:
        raise RuntimeError("本机没有 Go。画布后端需要 Go 才能启动。")
    _set(phase="build-api", message="正在编译画布后端")
    exe.parent.mkdir(parents=True, exist_ok=True)
    _run([go, "build", "-o", str(exe), "."], cwd=root, env=_go_env(), log_name="go-build")
    if not exe.is_file():
        raise RuntimeError("画布后端编译失败。")
    return exe


def _ensure_web_packages(root: Path) -> None:
    web = root / "web"
    marker = web / "node_modules" / "next"
    if marker.exists():
        return
    bun = _which("bun")
    npm = _which("npm")
    if not bun and not npm:
        raise RuntimeError("本机没有 bun 或 npm。画布前端需要 Node 才能启动。")
    _set(phase="install", message="正在安装画布前端（第一次会久一些）")
    if bun:
        _run([bun, "install"], cwd=web, log_name="bun-install")
    else:
        _run([npm, "install"], cwd=web, log_name="npm-install")


def _ensure_web_build(root: Path) -> bool:
    web = root / "web"
    build_id = web / ".next" / "BUILD_ID"
    if build_id.is_file() and not _web_build_stale(web):
        return True
    bun = _which("bun")
    npm = _which("npm")
    _set(phase="build-web", message="正在编译画布界面（第一次会久一些）")
    try:
        if bun:
            _run([bun, "run", "build"], cwd=web, log_name="next-build")
        elif npm:
            _run([npm, "run", "build"], cwd=web, log_name="next-build")
        else:
            return False
    except Exception:
        return False
    return build_id.is_file()


def _web_build_stale(web: Path) -> bool:
    build_id = web / ".next" / "BUILD_ID"
    src = web / "src"
    if not build_id.is_file() or not src.is_dir():
        return True
    build_mtime = build_id.stat().st_mtime
    for path in src.rglob("*"):
        if path.is_file() and path.stat().st_mtime > build_mtime:
            return True
    return False


def _start_api(root: Path, exe: Path, port: int) -> None:
    global _api_proc
    _kill(_api_proc)
    _set(phase="start-api", message="正在启动画布后端")
    db = data_dir() / "infinite-canvas.db"
    env = os.environ.copy()
    env.update({
        "PORT": str(port),
        "STORAGE_DRIVER": "sqlite",
        "DATABASE_DSN": str(db.as_posix()),
        "JWT_SECRET": _jwt_secret(),
        "JWT_EXPIRE_HOURS": "8760",
        "ADMIN_USERNAME": "admin",
        "ADMIN_PASSWORD": _admin_password(),
        "AI_LOG_DIR": str(data_dir() / "logs" / "ai-calls"),
        "PUBLIC_BASE_URL": f"http://127.0.0.1:{port}",
    })
    log = _open_log("api")
    _api_proc = subprocess.Popen(
        [str(exe)],
        cwd=str(root),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=_creation_flags(),
    )
    _wait_http(f"http://127.0.0.1:{port}/api/health", 40, "画布后端启动超时")


def _start_web(root: Path, web_port: int, api_port: int, production: bool) -> int:
    global _web_proc
    _kill(_web_proc)
    if _port_open(web_port):
        pid = _pid_listening(web_port)
        if pid and _is_our_canvas_pid(pid):
            _kill_port(web_port)
        else:
            web_port = _free_port(WEB_PORT_START)
    _set(phase="start-web", message="正在启动画布界面", web_port=web_port)
    web = root / "web"
    env = os.environ.copy()
    env.update({
        "PORT": str(web_port),
        "API_BASE_URL": f"http://127.0.0.1:{api_port}",
        "YANYI_BRIDGE_FILE": str(bridge_file()),
        "HOSTNAME": "127.0.0.1",
        "NODE_ENV": "production" if production else "development",
    })
    cmd = _next_cmd(web, production, web_port)
    timeout = 90 if production else 180
    log = _open_log("web")
    _web_proc = subprocess.Popen(
        cmd,
        cwd=str(web),
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=_creation_flags(),
    )
    _wait_http(f"http://127.0.0.1:{web_port}", timeout, "画布界面启动超时")
    return web_port


def _go_root() -> Path | None:
    """B06: 定位 Go 安装根目录。

    优先级：环境变量 GOROOT / YANYI_GOROOT → PATH 上的 go → 兼容回退 D:\\tools\\go。
    不再硬编码开发机路径，同时保留对老环境的兼容。
    """
    candidates: list[Path] = []
    for key in ("GOROOT", "YANYI_GOROOT"):
        value = os.environ.get(key, "").strip()
        if value:
            candidates.append(Path(value))
    found = shutil.which("go") or ""
    if found:
        # go.exe 通常在 <root>/bin/go.exe
        try:
            candidates.append(Path(found).resolve().parent.parent)
        except OSError:
            pass
    candidates.append(Path(r"D:\tools\go"))  # 兼容回退
    for cand in candidates:
        try:
            if (cand / "bin" / "go.exe").is_file() or (cand / "bin" / "go").is_file():
                return cand
        except OSError:
            continue
    return None


def _go_env() -> dict[str, str]:
    env = os.environ.copy()
    tools = _go_root()
    if tools is not None:
        env["GOROOT"] = str(tools)
        env["PATH"] = str(tools / "bin") + os.pathsep + env.get("PATH", "")
    else:
        env.pop("GOROOT", None)
    return env


def _jwt_secret() -> str:
    path = data_dir() / "jwt.secret"
    if path.is_file():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    secret = os.urandom(24).hex()
    path.write_text(secret, encoding="utf-8")
    return secret


def _admin_password() -> str:
    """B05: 画布后端管理员密码改为每设备随机生成并落盘（仿 _jwt_secret）。

    仍然允许通过环境变量 YANYI_CANVAS_ADMIN_PASSWORD 显式覆盖，便于高级用户。
    """
    override = os.environ.get("YANYI_CANVAS_ADMIN_PASSWORD", "").strip()
    if override:
        return override
    path = data_dir() / "canvas-admin.secret"
    try:
        if path.is_file():
            token = path.read_text(encoding="utf-8").strip()
            if token:
                return token
        secret = secrets.token_urlsafe(18)
        path.write_text(secret, encoding="utf-8")
        return secret
    except OSError:
        # 落盘失败时至少不要退回硬编码常量，用进程内随机值
        return secrets.token_urlsafe(18)


def _which(name: str) -> str:
    found = shutil.which(name) or ""
    if found.lower().endswith(".cmd") or found.lower().endswith(".bat"):
        exe = Path(found).with_suffix(".exe")
        if exe.is_file():
            return str(exe)
        bundled = Path(found).parent / "node_modules" / name / "bin" / f"{name}.exe"
        if bundled.is_file():
            return str(bundled)
    return found


def _next_cmd(web: Path, production: bool, port: int) -> list[str]:
    node = _which("node")
    next_js = web / "node_modules" / "next" / "dist" / "bin" / "next"
    if node and next_js.is_file():
        if production:
            return [node, str(next_js), "start", "-H", "127.0.0.1", "-p", str(port)]
        return [node, str(next_js), "dev", "--webpack", "-H", "127.0.0.1", "-p", str(port)]
    raise RuntimeError("本机没有 Node 或未安装 Next，无法启动画布界面。")


def _http_ok(url: str, timeout: float = 0.35) -> bool:
    port = _url_port(url)
    if port and not _port_open(port):
        return False
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout):
            return True
    except Exception:
        return False


def _url_port(url: str) -> int:
    try:
        host = urlparse(url)
        if host.port:
            return int(host.port)
        if host.scheme == "https":
            return 443
        if host.scheme == "http":
            return 80
        return 0
    except Exception:
        return 0


def _api_ok(port: int) -> bool:
    return bool(port and _http_ok(f"http://127.0.0.1:{port}/api/health"))


def _web_ok(port: int) -> bool:
    if not port or not _port_open(port):
        return False
    return _http_ok(f"http://127.0.0.1:{port}/api/yanyi-bridge") or _http_ok(f"http://127.0.0.1:{port}/")


def _ports_file() -> Path:
    return data_dir() / "host-ports.json"


def _remember_ports(api_port: int, web_port: int, url: str) -> None:
    if not api_port or not web_port:
        return
    try:
        _ports_file().write_text(
            json.dumps({"api_port": api_port, "web_port": web_port, "url": url}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def _remembered_ports() -> dict[str, Any] | None:
    try:
        data = json.loads(_ports_file().read_text(encoding="utf-8"))
    except Exception:
        return None
    api_port = int(data.get("api_port") or 0)
    web_port = int(data.get("web_port") or 0)
    if not api_port or not web_port:
        return None
    return {
        "api_port": api_port,
        "web_port": web_port,
        "url": str(data.get("url") or f"http://127.0.0.1:{web_port}"),
    }


def _port_open(port: int) -> bool:
    if not port:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.15)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        if not _port_open(port):
            return port
    raise RuntimeError("找不到画布可用端口。")


def _pid_command(pid: int) -> str:
    if not pid:
        return ""
    # N-2: Win11 24H2 已移除 wmic，优先用 PowerShell CIM。
    cmd = (
        "(Get-CimInstance Win32_Process -Filter \"ProcessId="
        f"{int(pid)}"
        "\").CommandLine"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            creationflags=_creation_flags(),
            text=True,
            errors="ignore",
        ).strip()
        if out:
            return out
    except Exception:
        pass
    # 回退：老系统（Win10 及之前）仍可用 wmic
    try:
        out = subprocess.check_output(
            ["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine", "/value"],
            creationflags=_creation_flags(),
            text=True,
            errors="ignore",
        )
    except Exception:
        return ""
    for line in out.splitlines():
        if line.lower().startswith("commandline="):
            return line.split("=", 1)[1].strip()
    return ""


def _is_our_canvas_pid(pid: int) -> bool:
    if not pid:
        return False
    with _lock:
        if _web_proc and pid == _web_proc.pid:
            return True
        if _api_proc and pid == _api_proc.pid:
            return True
    cmd = _pid_command(pid).lower().replace("/", "\\")
    if not cmd:
        return False
    markers = [
        "infinite-canvas",
        "yanyi-bridge",
        str(source_dir() / "web").lower().replace("/", "\\"),
        str(source_dir() / "bin").lower().replace("/", "\\"),
    ]
    return any(marker and marker in cmd for marker in markers)


def _pid_listening(port: int) -> int:
    try:
        out = subprocess.check_output(
            ["netstat", "-ano"],
            creationflags=_creation_flags(),
            text=True,
            errors="ignore",
        )
    except Exception:
        return 0
    needle = f":{port} "
    for line in out.splitlines():
        if "LISTENING" not in line or needle not in line:
            continue
        parts = line.split()
        if parts and parts[-1].isdigit():
            return int(parts[-1])
    return 0


def _kill_port(port: int) -> None:
    pid = _pid_listening(port)
    if not pid or not _is_our_canvas_pid(pid):
        return
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_creation_flags(),
    )


def _kill_extra_web_ports(keep: int) -> None:
    for port in range(WEB_PORT_START, WEB_PORT_START + 20):
        if port != keep and _port_open(port):
            _kill_port(port)


def _peek_running() -> dict[str, Any] | None:
    remembered = _remembered_ports()
    api_port = int((remembered or {}).get("api_port") or 0)
    web_port = int((remembered or {}).get("web_port") or 0)
    if not _api_ok(api_port):
        api_port = 0
        for port in (API_PORT_START, API_PORT_START + 1, API_PORT_START + 2):
            if _api_ok(port):
                api_port = port
                break
    if not _web_ok(web_port):
        web_port = 0
        for port in (WEB_PORT_START, WEB_PORT_START + 1, WEB_PORT_START + 2):
            if _web_ok(port):
                web_port = port
                break
    if not api_port or not web_port:
        return None
    return {
        "url": f"http://127.0.0.1:{web_port}",
        "api_port": api_port,
        "web_port": web_port,
    }


def _adopt_running() -> dict[str, Any] | None:
    found = _peek_running()
    if not found:
        return None
    _set(
        ready=True,
        phase="ready",
        message="无限画布已就绪",
        error="",
        url=str(found["url"]),
        api_port=int(found["api_port"]),
        web_port=int(found["web_port"]),
    )
    _remember_ports(int(found["api_port"]), int(found["web_port"]), str(found["url"]))
    return status()


def _alive(proc: subprocess.Popen[bytes] | None) -> bool:
    return bool(proc and proc.poll() is None)


def _kill(proc: subprocess.Popen[bytes] | None) -> None:
    if not proc or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_creation_flags(),
        )
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except Exception:
        proc.kill()


def _creation_flags() -> int:
    return CREATE_NO_WINDOW if os.name == "nt" else 0


def _open_log(name: str):
    path = data_dir() / "logs" / f"{name}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return open(path, "ab", buffering=0)


def _run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None, log_name: str = "cmd") -> None:
    log = _open_log(log_name)
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env or os.environ.copy(),
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=_creation_flags(),
        )
    finally:
        log.close()
    if result.returncode != 0:
        raise RuntimeError(f"命令失败（{log_name}），退出码 {result.returncode}")


def _wait_http(url: str, timeout: float, error: str) -> None:
    deadline = time.time() + timeout
    last = ""
    proc = _api_proc if "/api/health" in url else _web_proc
    while time.time() < deadline:
        if _http_ok(url):
            return
        if proc is not None and proc.poll() is not None:
            if _http_ok(url):
                return
            raise RuntimeError(f"{error}：进程已退出（{proc.returncode}）")
        last = "等待服务就绪"
        time.sleep(0.4)
    raise RuntimeError(f"{error}：{last}")


atexit.register(stop)
