"""本地配音日志: 控制台 + data/logs/yyyy-mm-dd.local-dub.log。"""
from __future__ import annotations

import logging
from datetime import datetime


def _log_dir():
    from ..paths import app_dir

    path = app_dir() / "data" / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_logger(name: str = "local_dub") -> logging.Logger:
    logger = logging.getLogger(f"local_dub.{name}")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
    logger.addHandler(ch)
    try:
        fh = logging.FileHandler(
            _log_dir() / f"{datetime.now().strftime('%Y-%m-%d')}.local-dub.log",
            encoding="utf-8",
        )
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except OSError:
        pass
    return logger
