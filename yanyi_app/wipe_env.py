from __future__ import annotations

import os
from pathlib import Path


from .paths import app_dir

_APP_ROOT = app_dir()
WIPE_ENV_CANDIDATES = (
    _APP_ROOT / ".env.local",
    _APP_ROOT / ".env",
)
DEFAULT_GOODLINE_BASE = "https://goodline.simplemokey.com/api/openAi"
GOODLINE_KEY_NAMES = ("GOODLINE_API_KEY", "GOLDEN_API_KEY", "SIMPLEMOKEY_API_KEY")


def load_dotenv_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def apply_wipe_env(overwrite: bool = False) -> Path | None:
    """Load Goodline credentials from local env files into process env."""
    loaded: Path | None = None
    for path in WIPE_ENV_CANDIDATES:
        values = load_dotenv_file(path)
        if not values:
            continue
        for key, value in values.items():
            if not value:
                continue
            if overwrite or not str(os.environ.get(key) or "").strip():
                os.environ[key] = value
        loaded = loaded or path
    return loaded


def wipe_env_status() -> dict[str, object]:
    path = apply_wipe_env()
    goodline = goodline_api_key()
    return {
        "configured": bool(goodline),
        "source": str(path) if path else "",
        "goodline_masked": _mask(goodline),
    }


def goodline_api_base() -> str:
    apply_wipe_env()
    raw = (os.environ.get("GOODLINE_API_BASE") or DEFAULT_GOODLINE_BASE).strip().rstrip("/")
    return raw or DEFAULT_GOODLINE_BASE


def goodline_api_key() -> str:
    # 配置文件（设置页保存）优先于 .env：避免 .env 里的旧密钥静默覆盖用户更新的密钥
    try:
        from .config import load_config

        configured = str(load_config().get("goodline_api_key") or "").strip()
    except Exception:
        configured = ""
    if configured:
        return configured
    # 用户显式清空密钥后，不再从 .env 回填旧值
    if _goodline_cleared():
        return ""
    apply_wipe_env()
    for name in GOODLINE_KEY_NAMES:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def _goodline_cleared() -> bool:
    try:
        from .config import load_config

        return load_config().get("goodline_key_cleared") is True
    except Exception:
        return False


def is_goodline_configured() -> bool:
    return bool(goodline_api_key())


def is_tencent_configured() -> bool:
    from .cos_upload import cos_configured

    return bool(cos_configured())


def set_goodline_api_key(key: str) -> None:
    value = (key or "").strip()
    if value:
        os.environ["GOODLINE_API_KEY"] = value
        _set_cleared_flag(False)
    else:
        # 清除密钥时把进程 env 里的旧值一并清掉，避免残留覆盖
        for name in GOODLINE_KEY_NAMES:
            os.environ.pop(name, None)
        # 记录"显式清空"状态，阻止 .env 回填旧值
        _set_cleared_flag(True)


def _set_cleared_flag(cleared: bool) -> None:
    try:
        from .config import load_config, save_config

        config = load_config()
        config["goodline_key_cleared"] = cleared
        save_config(config)
    except Exception:
        pass


def active_wipe_provider(preferred: str | None = None) -> str:
    choice = (preferred or "").strip().lower()
    if not choice:
        try:
            from .config import load_config

            choice = str(load_config().get("wipe_provider") or "").strip().lower()
        except Exception:
            choice = ""
        choice = choice or (os.environ.get("WIPE_PROVIDER") or "auto").strip().lower()
    # 无痕通道已下线：旧配置里的 wuhen 按自动处理；阿里云通道已移除
    if choice in {"wuhen", "wuhenai", "suyoo", "clipflow", "aliyun", "alibaba"}:
        choice = "auto"
    goodline = is_goodline_configured()
    tencent = is_tencent_configured()
    if choice in {"goodline", "golden", "simplemokey", "monkey"}:
        return "goodline" if goodline else ""
    if choice in {"tencent", "tencent_mps", "mps"}:
        return "tencent" if tencent else ""
    if goodline:
        return "goodline"
    return "tencent" if tencent else ""


def wipe_provider_options() -> list[dict[str, str]]:
    """UI choices for provider selection."""
    return [
        {"id": "auto", "label": "自动"},
        {"id": "tencent", "label": "腾讯云 201/303"},
        {"id": "goodline", "label": "去水印"},
    ]


def _mask(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) < 6:
        return "已填写"
    if len(value) < 10:
        return f"{value[:2]}········{value[-2:]}"
    return f"{value[:4]}········{value[-4:]}"
