"""Separate local setting for the optional GT3 audio feature.

No changes to the compiled Params key registry or manager behavior.
The v1 SSH flag is intentionally not read: updates require explicit fresh opt-in.
"""
from pathlib import Path

ENGINE_AUDIO_FLAG = Path("/data/virtual_engine_audio_v2_enabled")


def engine_audio_enabled(flag: Path = ENGINE_AUDIO_FLAG) -> bool:
  try:
    return flag.is_file()
  except OSError:
    return False


def set_engine_audio_enabled(enabled: bool, flag: Path = ENGINE_AUDIO_FLAG) -> None:
  if enabled:
    flag.touch(exist_ok=True)
  else:
    flag.unlink(missing_ok=True)
