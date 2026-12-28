"""Offline example: python -m openpilot.selfdrive.ui.virtual_engine_demo /tmp/engine.wav."""
import argparse
import wave
import numpy as np
from openpilot.selfdrive.ui.virtual_engine import EngineSynth, VirtualGearbox


def render_demo(path, recordings=True):
  # Synthetic speed and pedal only: no subscriptions, CAN, or car connection.
  sr, chunk = 48000, 4096
  times = np.array([0, 1, 3, 5, 7, 9, 11, 12.0, 14, 16, 18, 20], dtype=float)
  mph = np.array([0, 0, 13, 20, 29, 35, 50, 54, 41, 30, 15, 0], dtype=float)
  gearbox, synth = VirtualGearbox(), EngineSynth(sr, use_recordings=recordings)
  parts = []
  prev = 0.
  for start in range(0, int(times[-1] * sr), chunk):
    t = start / sr
    v = float(np.interp(t, times, mph)) / 2.236936
    pedal = 1 <= t < 12
    acceleration = (v - prev) / (chunk / sr)
    prev = v
    state = gearbox.step(v, pedal, acceleration, t)
    parts.append(synth.render(min(chunk, int(times[-1] * sr) - start), state))
  pcm = np.concatenate(parts)
  # Preview boost only (not used by the device), for comfortable auditioning.
  pcm = np.clip(pcm * 7., -1., 1.)
  with wave.open(path, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(sr)
    w.writeframes((pcm * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("output")
  parser.add_argument("--synth-only", action="store_true")
  args = parser.parse_args()
  render_demo(args.output, not args.synth_only)
