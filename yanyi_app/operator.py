"""运营侧：余额（人民币元）、PIN 锁定密钥，发给客户后不必再填 Key。"""
from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from typing import Any

from .billing import format_rmb
from .config import (
    MAX_CREDITS_RMB,
    MAX_CREDIT_CHARGE_RMB,
    adjust_credits_rmb,
    load_config,
    save_config,
)
from .errors import SDKError
from .paths import app_dir

_unlocked = False

# 旧版固定盐 + 单轮 SHA256（历史兼容用，仅用于验证老用户已设置的 PIN）
_LEGACY_SALT = "yizhi-op|"
_LEGACY_PREFIX = "sha256:"

# 新版 PBKDF2-HMAC-SHA256 迭代次数（暴力破解 4 位 PIN 的成本提升 ~数万倍）
_PBKDF2_ROUNDS = 200_000
_PBKDF2_PREFIX = "pbkdf2:sha256:"
_SALT_BYTES = 16


def _legacy_hash(pin: str) -> str:
    return hashlib.sha256(f"{_LEGACY_SALT}{pin.strip()}".encode("utf-8")).hexdigest()


def _salt_file():
    return app_dir() / "data" / "operator.salt"


def _load_salt() -> bytes:
    """B07: 每设备随机盐，落盘到 data/operator.salt；不存在则生成。

    落盘失败时退回进程内随机盐（当次会话内自洽），绝不使用固定盐。
    """
    path = _salt_file()
    try:
        if path.is_file():
            stored = path.read_text(encoding="utf-8").strip()
            if stored:
                return bytes.fromhex(stored)
        salt = secrets.token_bytes(_SALT_BYTES)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(salt.hex(), encoding="utf-8")
        return salt
    except (OSError, ValueError):
        return secrets.token_bytes(_SALT_BYTES)


def _rnd_hash(pin: str, salt: bytes) -> str:
    """新版：PBKDF2-HMAC-SHA256，返回 'pbkdf2:sha256:<rounds>:<salt_hex>:<digest_hex>'。"""
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.strip().encode("utf-8"), salt, _PBKDF2_ROUNDS
    )
    return f"{_PBKDF2_PREFIX}{_PBKDF2_ROUNDS}:{salt.hex()}:{digest.hex()}"


def _verify(pin: str, stored: str) -> bool:
    """校验 PIN。兼容新版 PBKDF2 与旧版固定盐 SHA256。

    旧版命中时返回 True；调用方负责在成功后升级为新算法（平滑迁移）。
    """
    stored = (stored or "").strip()
    if not stored:
        return False
    if stored.startswith(_PBKDF2_PREFIX):
        try:
            _, _, rounds, salt_hex, digest_hex = stored.split(":", 4)
            salt = bytes.fromhex(salt_hex)
            calc = hashlib.pbkdf2_hmac(
                "sha256", pin.strip().encode("utf-8"), salt, int(rounds)
            )
            return hmac.compare_digest(calc.hex(), digest_hex)
        except (ValueError, TypeError):
            return False
    # 旧版（可能是 'sha256:<hex>' 或裸 hex）
    legacy = stored[len(_LEGACY_PREFIX):] if stored.startswith(_LEGACY_PREFIX) else stored
    return hmac.compare_digest(_legacy_hash(pin), legacy)


def _looks_legacy(stored: str) -> bool:
    return not (stored or "").strip().startswith(_PBKDF2_PREFIX)


def _pin_hash(pin: str) -> str:
    """生成新版 PIN 哈希（B07：每设备随机盐 + PBKDF2）。"""
    return _rnd_hash(pin, _load_salt())


def is_unlocked() -> bool:
    return _unlocked


def client_mode(config: dict[str, Any] | None = None) -> bool:
    cfg = config if config is not None else load_config()
    return bool(cfg.get("client_mode"))


def credits_rmb(config: dict[str, Any] | None = None) -> float:
    """读取余额（元）：非法值回退 0，并夹到上限，避免脏数据把界面撑爆。"""
    cfg = config if config is not None else load_config()
    try:
        value = float(cfg.get("credits_rmb") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return min(max(0.0, value), MAX_CREDITS_RMB)


def public_status(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = config if config is not None else load_config()
    locked = client_mode(cfg)
    bal = credits_rmb(cfg)
    return {
        "client_mode": locked,
        "unlocked": _unlocked,
        "has_pin": bool(str(cfg.get("operator_pin_hash") or "").strip()),
        "credits_rmb": round(bal, 2),
        "credits_text": format_rmb(bal),
    }


def require_credits(config: dict[str, Any] | None = None) -> None:
    cfg = config if config is not None else load_config()
    if not client_mode(cfg):
        return
    if credits_rmb(cfg) < 0.01:
        raise SDKError("余额不足，请联系服务商充值后再配音")


def deduct_credits(amount_rmb: float) -> float:
    cfg = load_config()
    if not client_mode(cfg):
        return credits_rmb(cfg)
    try:
        amount = float(amount_rmb)
    except (TypeError, ValueError):
        amount = 0.0
    return adjust_credits_rmb(-max(0.0, amount) if math.isfinite(amount) else 0.0)


def set_pin(new_pin: str, old_pin: str = "") -> None:
    pin = (new_pin or "").strip()
    if len(pin) < 4:
        raise SDKError("运营密码至少 4 位")
    cfg = load_config()
    stored = str(cfg.get("operator_pin_hash") or "").strip()
    if stored:
        if not _verify(old_pin, stored):
            raise SDKError("原运营密码不正确")
    cfg["operator_pin_hash"] = _pin_hash(pin)
    save_config(cfg)
    global _unlocked
    _unlocked = True


def unlock(pin: str) -> bool:
    cfg = load_config()
    stored = str(cfg.get("operator_pin_hash") or "").strip()
    if not stored:
        raise SDKError("还没设置运营密码。请先在本机填好密钥，再设置密码锁定给客户用。")
    if not _verify(pin, stored):
        raise SDKError("运营密码不正确")
    # B07 平滑迁移：老用户用旧算法验证通过后，自动升级为新算法，避免被锁在外面。
    if _looks_legacy(stored):
        try:
            cfg["operator_pin_hash"] = _pin_hash(pin)
            save_config(cfg)
        except Exception:
            pass
    global _unlocked
    _unlocked = True
    return True


def lock() -> None:
    global _unlocked
    _unlocked = False


def add_credits(amount_rmb: float) -> float:
    if not _unlocked:
        raise SDKError("请先从设置底部「运营入口」解锁再充值")
    try:
        amount = float(amount_rmb)
    except (TypeError, ValueError):
        raise SDKError("单次充值金额不对，请输入数字") from None
    if not math.isfinite(amount) or amount <= 0 or amount > MAX_CREDIT_CHARGE_RMB:
        raise SDKError(
            f"单次充值金额不对，请输入 1 到 {MAX_CREDIT_CHARGE_RMB:g} 之间的数字"
        )
    return adjust_credits_rmb(amount)


def set_client_mode(enabled: bool) -> None:
    if not _unlocked:
        raise SDKError("请先从设置底部「运营入口」解锁")
    cfg = load_config()
    cfg["client_mode"] = bool(enabled)
    save_config(cfg)


def assert_can_edit_keys(config: dict[str, Any] | None = None) -> None:
    cfg = config if config is not None else load_config()
    if not client_mode(cfg):
        return
    if not _unlocked:
        raise SDKError("线路已配置，客户不用填密钥。运营请从设置底部「运营入口」解锁。")


def new_session_token() -> str:
    return secrets.token_hex(8)
