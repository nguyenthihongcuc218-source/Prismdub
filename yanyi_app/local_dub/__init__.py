"""配音管线：阿里百炼 ASR → DeepSeek 翻译 → Azure TTS → ffmpeg 合成。

接入砚译的配置（config.json）与本机任务队列（jobs.py）。
"""
from .runner import local_dub_status, run_local_dub, supported_target_langs

__all__ = ["local_dub_status", "run_local_dub", "supported_target_langs"]
