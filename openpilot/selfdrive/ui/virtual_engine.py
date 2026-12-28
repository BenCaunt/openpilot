"""Experimental audio-only flat-six synthesizer. No vehicle commands or messaging."""
from dataclasses import dataclass
import math
from pathlib import Path
import wave
import numpy as np

MAX_SPEED_MPH = 70.0
IDLE = 1100.0
REDLINE = 8600.0
MAX_GAIN = 0.075   # peak relative to full-scale PCM; never change alert gain
TABLE_SIZE = 4096
# Deliberately shortened virtual gears, in RPM per mph, not real transmission ratios.
RATIOS = (435.0, 245.0, 170.0, 124.0, 98.0)
UP_MPH = (17.0, 30.0, 44.0, 60.0)
DOWN_MPH = (11.0, 23.0, 36.0, 49.0)


@dataclass(frozen=True)
class EngineFrame:
  rpm: float
  load: float
  cut: float
  timestamp: float


class VirtualGearbox:
  def __init__(self):
    self.gear = 0
    self.prev_pedal = False
    self.ready = False
    self.last_shift = -100.0
    self.blip_until = -100.0

  def reset(self):
    self.__init__()

  def step(self, speed_mps, pedal, acceleration, now):
    if not all(math.isfinite(x) for x in (speed_mps, acceleration, now)):
      self.reset()
      raise ValueError("non-finite vehicle data")
    mph = min(MAX_SPEED_MPH, max(0.0, speed_mps * 2.236936))
    pedal = bool(pedal)
    if not self.ready:
      self.gear = sum(mph >= v for v in UP_MPH)
      self.prev_pedal = pedal
      self.ready = True
    if mph < 2.0:
      self.gear = 0
      self.blip_until = -100.0
    elif now - self.last_shift >= 0.75:
      if pedal and self.gear < len(UP_MPH) and mph >= UP_MPH[self.gear]:
        self.gear += 1
        self.last_shift = now
        self.blip_until = -100.0
      elif self.gear > 0 and mph < DOWN_MPH[self.gear - 1]:
        self.gear -= 1
        self.last_shift = now
        self.blip_until = now + 0.32
      elif self.prev_pedal and not pedal and mph > 7.0:
        if self.gear > 0 and mph * RATIOS[self.gear - 1] <= REDLINE - 450:
          self.gear -= 1
          self.last_shift = now
        self.blip_until = now + 0.40
    # A quick lift immediately after another shift still gets a short blip,
    # without commanding a second virtual shift during the cooldown.
    if self.prev_pedal and not pedal and mph > 7.0 and now - self.last_shift < 0.75:
      self.blip_until = max(self.blip_until, now + 0.35)
    self.prev_pedal = pedal
    rpm = max(IDLE, mph * RATIOS[self.gear])
    # Idle/launch growl, and a naturally decaying lift-off rev match.
    if pedal and mph < 4:
      rpm = max(rpm, IDLE + 450.0 * min(mph / 4.0, 1.0))
    blip = max(0.0, min((self.blip_until - now) / 0.40, 1.0))
    rpm = min(REDLINE, rpm + 680.0 * blip)
    load = (0.56 + 0.40 * min(max(acceleration, 0.0) / 2.0, 1.0)) if pedal else 0.16
    load = max(load, 0.70 * blip)
    # Short torque interruption on a virtual upshift; no actual torque command.
    cut = 0.32 if pedal and now - self.last_shift < 0.13 else 1.0
    return EngineFrame(rpm, load, cut, now)


def _make_table(loaded, speaker=False):
  # One four-stroke cycle = two crank revolutions. Six evenly spaced firings.
  # Non-harmonic-in-firing-rate orders model bank imbalance and mechanical texture.
  x = 2.0 * np.pi * np.arange(TABLE_SIZE, dtype=np.float64) / TABLE_SIZE
  out = np.zeros_like(x)
  orders = ((1, .07), (2, .055), (3, .15), (5, .07), (6, .96), (7, .05),
            (9, .13), (12, .55), (15, .10), (18, .34), (24, .23),
            (30, .16), (36, .13), (42, .09), (48, .065), (54, .04), (60, .025))
  for order, amplitude in orders:
    if order >= 12:
      amplitude *= (1.0 if loaded else 0.43) * (1.0 + 0.4 * math.exp(-((order - 24) / 12) ** 2))
    # Low-RPM firing fundamentals can fall below the little speaker's useful range.
    # Emphasize audible exhaust orders, not noise, for a recognizable flat-six tone.
    if speaker:
      amplitude *= 0.28 if order < 12 else (2.5 if order <= 36 else 0.9)
    # Exhaust pulse ringing, soft saturation, and asymmetric pulse shape.
    out += amplitude * np.sin(order * x + .28 * math.sqrt(order))
  out = np.tanh(out * (1.25 if loaded else 0.9))
  out -= out.mean()
  return (out / max(np.max(np.abs(out)), 1.e-6)).astype(np.float32)



class RecordedLoops:
  """Pitch-track and crossfade the credited on/off-throttle GT3 RS recordings."""
  def __init__(self, folder, sample_rate):
    self.rpms = np.arange(2000, 8001, 1000)
    self.samples = {}
    self.positions = {}
    for layer in ("on", "off"):
      for rpm in self.rpms:
        with wave.open(str(folder / f"{layer}_{rpm}.wav"), "rb") as reader:
          if reader.getnchannels() != 1 or reader.getsampwidth() != 2 or reader.getframerate() != sample_rate:
            raise ValueError("unexpected engine sample format")
          data = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        data -= data.mean()
        rms = float(np.sqrt(np.mean(data * data)))
        if rms < .001:
          raise ValueError("empty engine sample")
        # Normalize RMS gently, preserving the captured dynamics.
        data = np.tanh(data * min(8.0, .32 / rms)).astype(np.float32)
        # The lowest recorded loops carry camera/road hiss. Smoothly low-pass
        # the periodic sample at load time (no processing in the audio callback).
        if rpm <= 3000:
          spectrum = np.fft.rfft(data)
          hz = np.fft.rfftfreq(len(data), 1.0 / sample_rate)
          cutoff = 1600.0 + (rpm - 2000) * 0.6
          data = np.fft.irfft(spectrum / np.sqrt(1.0 + (hz / cutoff) ** 8), n=len(data)).astype(np.float32)
        self.samples[layer, rpm] = data
        self.positions[layer, rpm] = 0.0

  def render(self, rpms, loads):
    clamped = np.clip(rpms, 2000., 8000.)
    cumulative_rpm = np.cumsum(rpms)
    mix = np.zeros_like(rpms)
    for layer in ("on", "off"):
      throttle = loads if layer == "on" else 1.0 - loads
      for anchor in self.rpms:
        key = (layer, anchor)
        data = self.samples[key]
        start = self.positions[key]
        # All phases advance even when their loop is outside the active bin.
        self.positions[key] = float((start + cumulative_rpm[-1] / anchor) % len(data))
        if anchor + 1000 < clamped.min() or anchor - 1000 > clamped.max():
          continue
        weight = throttle * np.maximum(0.0, 1.0 - np.abs(clamped - anchor) / 1000.0)
        pos = (start + cumulative_rpm / anchor) % len(data)
        i = pos.astype(np.int32)
        frac = pos - i
        sample = data[i] + (data[(i + 1) % len(data)] - data[i]) * frac
        mix += sample * weight
    return mix


class EngineSynth:
  """Phase-continuous crossfade of two exhaust wavetables at virtual RPM."""
  def __init__(self, sample_rate=48000, use_recordings=True):
    self.sample_rate = sample_rate
    self.coast = _make_table(False)
    self.power = _make_table(True)
    self.speaker_coast = _make_table(False, speaker=True)
    self.speaker_power = _make_table(True, speaker=True)
    self.phase = 0.0
    self.rpm = IDLE
    self.load = 0.0
    self.gain = 0.0
    self.recordings = None
    if use_recordings:
      try:
        self.recordings = RecordedLoops(Path(__file__).parent / "virtual_engine_samples", sample_rate)
      except (OSError, ValueError, wave.Error):
        # Always allow the fully generated fallback when assets are unavailable.
        pass

  def mute(self):
    self.gain = 0.0

  def render(self, frames, state):
    if frames <= 0:
      return np.zeros(max(0, frames), dtype=np.float32)
    if not all(math.isfinite(x) for x in (state.rpm, state.load, state.cut)):
      self.mute()
      return np.zeros(frames, dtype=np.float32)
    dt = frames / self.sample_rate
    target_rpm = min(REDLINE, max(IDLE, state.rpm))
    next_rpm = self.rpm + (target_rpm - self.rpm) * (1.0 - math.exp(-dt / .085))
    rpms = np.linspace(self.rpm, next_rpm, frames, dtype=np.float64)
    freq = rpms / 120.0
    step = freq * TABLE_SIZE / self.sample_rate
    idx = (self.phase + np.cumsum(step)) % TABLE_SIZE
    self.phase = float(idx[-1])
    self.rpm = next_rpm
    base = idx.astype(np.int32)
    nxt = (base + 1) % TABLE_SIZE
    frac = idx - base
    coast = self.coast[base] + (self.coast[nxt] - self.coast[base]) * frac
    power = self.power[base] + (self.power[nxt] - self.power[base]) * frac
    target_load = min(1.0, max(0.0, state.load))
    next_load = self.load + (target_load - self.load) * (1.0 - math.exp(-dt / .07))
    loads = np.linspace(self.load, next_load, frames)
    self.load = next_load
    tone = coast + (power - coast) * loads
    # Blend in speaker-voiced harmonics at low engine speeds, where the
    # fundamental is inaudible. Fade rather than switching at an RPM threshold.
    low = np.clip((4500.0 - rpms) / 2000.0, 0.0, 1.0)
    speaker_coast = self.speaker_coast[base] + (self.speaker_coast[nxt] - self.speaker_coast[base]) * frac
    speaker_power = self.speaker_power[base] + (self.speaker_power[nxt] - self.speaker_power[base]) * frac
    speaker_tone = speaker_coast + (speaker_power - speaker_coast) * loads
    tone = tone * (1.0 - 0.85 * low) + speaker_tone * (0.85 * low)
    if self.recordings is not None:
      recorded = self.recordings.render(rpms, loads)
      # Keep authentic exhaust loops audible, but retain the stable tone
      # when noisy low-speed recordings would otherwise dominate.
      blend = (.76 - .40 * low) * np.clip((rpms - 1500) / 500.0, 0., 1.)
      tone = tone * (1.0 - blend) + recorded * blend
    # Increase average level without increasing the safety-critical peak cap.
    tone = tone * (1.0 - low) + np.tanh(2.0 * tone) * low
    # Speed-dependent breath & amplitude, limited for the little device speaker.
    floor = .22 + .27 * float(np.clip((4500.0 - target_rpm) / 2000.0, 0.0, 1.0))
    target_gain = MAX_GAIN * (floor + (1.0 - floor) * target_load) * min(1.0, max(0.0, state.cut))
    next_gain = self.gain + (target_gain - self.gain) * (1.0 - math.exp(-dt / .045))
    gains = np.linspace(self.gain, next_gain, frames)
    self.gain = next_gain
    return np.clip(tone * gains, -MAX_GAIN, MAX_GAIN).astype(np.float32)


def eligible(car, selfdrive, car_valid, selfdrive_valid, now, car_time, selfdrive_time):
  """Fail closed unless manual Drive, valid recent data and zero active alerts."""
  return (car_valid and selfdrive_valid and 0 <= now - car_time <= 0.20
          and 0 <= now - selfdrive_time <= 0.20
          and car.canValid and not car.canTimeout
          and str(car.gearShifter) == "drive"
          and math.isfinite(car.vEgo) and 0 <= car.vEgo <= MAX_SPEED_MPH / 2.236936
          and math.isfinite(car.aEgo)
          and not car.doorOpen and not car.seatbeltUnlatched
          and not car.parkingBrake and not car.stockAeb and not car.stockFcw
          and not car.vehicleSensorsInvalid and not car.carNotReady
          and not selfdrive.enabled and not selfdrive.active and str(selfdrive.alertStatus) == "normal"
          and str(selfdrive.alertSound) == "none")
