"""本地错误类型（业务可读错误，直接展示给用户）。"""

from __future__ import annotations


class SDKError(Exception):
    """业务可读错误：直接展示给用户。"""
