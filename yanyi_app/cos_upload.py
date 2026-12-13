"""腾讯云 COS 上传工具: Goodline 去水印 / 阿里 ASR 公网音频转发 共用。

由 goodline_wipe.py 和 local_dub/asr_dashscope.py 共用,
从 goodline_wipe.py 迁移出来避免两个业务模块相互耦合。
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .audio_helpers import NO_WINDOW  # 共享平台常量,避免循环 import


def upload_to_cos(
    local_path: Path,
    *,
    purpose: str = "wipe_temp",
) -> tuple[str, str]:
    """上传本地文件到腾讯云 COS，返回 (presigned_url, file_key)。

    Args:
        local_path: 要上传的本地文件
        purpose: 用途前缀，wipe_temp=去水印临时文件 / asr=ASR 音频
        file_key: 供删除的 COS 对象路径

    Returns:
        (presigned_url, file_key)
    """
    from .config import load_config

    cfg = load_config()
    secret_id = str(cfg.get("cos_secret_id") or "").strip()
    secret_key = str(cfg.get("cos_secret_key") or "").strip()
    bucket = str(cfg.get("cos_bucket") or "").strip()
    region = str(cfg.get("cos_region") or "ap-nanjing").strip()

    if not (secret_id and secret_key and bucket):
        raise RuntimeError("未配置腾讯云 COS，请到「设置」填写 COS 密钥和存储桶信息")

    try:
        from qcloud_cos import CosConfig, CosS3Client
    except ImportError as exc:
        raise RuntimeError(
            f"缺少 qcloud_cos 依赖，请执行 pip install cos-python-sdk-v5（{exc}）"
        ) from exc

    config = CosConfig(Region=region, SecretId=secret_id, SecretKey=secret_key)
    client = CosS3Client(config)

    file_key = f"{purpose}/{uuid.uuid4().hex[:8]}_{local_path.name}"
    client.upload_file(
        Bucket=bucket,
        Key=file_key,
        LocalFilePath=str(local_path),
        EnableMD5=False,
    )

    # 预签名有效期 24h，避免排队+轮询+熔断期间过期导致 Goodline 拉取失败但已扣费
    presigned_url = client.get_presigned_url(
        Method="GET",
        Bucket=bucket,
        Key=file_key,
        Expired=86400,
    )
    return presigned_url, file_key


def download_from_cos(file_key: str, dest: Path) -> Path:
    """从 COS 拉文件到本机。"""
    from .config import load_config

    cfg = load_config()
    secret_id = str(cfg.get("cos_secret_id") or "").strip()
    secret_key = str(cfg.get("cos_secret_key") or "").strip()
    bucket = str(cfg.get("cos_bucket") or "").strip()
    region = str(cfg.get("cos_region") or "ap-nanjing").strip()
    if not (secret_id and secret_key and bucket):
        raise RuntimeError("未配置腾讯云 COS，无法下载成片")
    from qcloud_cos import CosConfig, CosS3Client

    key = str(file_key or "").lstrip("/")
    dest.parent.mkdir(parents=True, exist_ok=True)
    client = CosS3Client(CosConfig(Region=region, SecretId=secret_id, SecretKey=secret_key))
    client.download_file(Bucket=bucket, Key=key, DestFilePath=str(dest))
    if not dest.is_file() or dest.stat().st_size <= 0:
        raise RuntimeError("COS 成片下载失败")
    return dest


def delete_from_cos(file_key: str) -> None:
    """删除 COS 上的临时文件，节约存储空间。

    即使删除失败也不影响主流程，仅打印警告。
    """
    if not file_key:
        return
    try:
        from .config import load_config

        cfg = load_config()
        secret_id = str(cfg.get("cos_secret_id") or "").strip()
        secret_key = str(cfg.get("cos_secret_key") or "").strip()
        bucket = str(cfg.get("cos_bucket") or "").strip()
        region = str(cfg.get("cos_region") or "ap-nanjing").strip()
        if not (secret_id and secret_key and bucket):
            return
        from qcloud_cos import CosConfig, CosS3Client

        config = CosConfig(Region=region, SecretId=secret_id, SecretKey=secret_key)
        client = CosS3Client(config)
        key = str(file_key or "").lstrip("/")
        client.delete_object(Bucket=bucket, Key=key)
        print(f"[cos] 已自动清理 COS 临时文件: {key}")
    except Exception as exc:
        print(f"[cos] 清理 COS 临时文件失败（不影响主流程）: {exc}")


def cos_configured() -> bool:
    """检查 COS 是否已完整配置（secret_id + secret_key + bucket 均有值）。"""
    try:
        from .config import load_config

        cfg = load_config()
        return bool(
            str(cfg.get("cos_secret_id") or "").strip()
            and str(cfg.get("cos_secret_key") or "").strip()
            and str(cfg.get("cos_bucket") or "").strip()
        )
    except Exception:
        return False
