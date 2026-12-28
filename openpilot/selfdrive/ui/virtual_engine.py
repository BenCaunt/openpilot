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


SPEAKER_RPMS = np.array([1100., 2000., 3500., 5000., 6500., 8600.])


def _make_table(loaded, rpm):
  # A four-stroke flat-six fires six times per two crank revolutions.
  # Preserve this periodicity; emphasize the harmonics in the speaker's useful
  # midrange rather than attempting to reproduce sub-bass it probably cannot play.
  x = 2.0 * np.pi * np.arange(TABLE_SIZE, dtype=np.float64) / TABLE_SIZE
  out = np.zeros_like(x)
  # Broad pulse/formant envelope, not a single fixed-pitch chime. As RPM climbs,
  # lower firing harmonics naturally move into the same useful frequency region.
  for order in range(6, 181, 6):
    harmonic = order / 6.
    hz = order * rpm / 120.
    # Favor 500–1800 Hz; retain some fundamental/body and upper exhaust texture.
    mid = math.exp(-.5 * (math.log(max(hz, 1.) / 920.) / .72) ** 2)
    body = .12 / (1. + (hz / 550.) ** 2)
    top = 1. / math.sqrt(1. + (hz / 3500.) ** 8)
    pulse = (harmonic ** -.38) * (1.0 if loaded else 1.0 / (1. + hz / 3000.))
    out += pulse * (mid + body) * top * np.sin(order * x + .25 * harmonic ** 1.35 + .12 * math.sqrt(order))
  # Subtle bank imbalance gives the periodic exhaust a little mechanical texture.
  for order, amp in ((3, .035), (9, .02), (15, .018), (21, .013)):
    out += amp * np.sin(order * x + .32 * math.sqrt(order))
  out -= out.mean()
  return (out / max(float(np.sqrt(np.mean(out * out))), 1.e-6) * .40).astype(np.float32)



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
        # Offline, speaker-oriented EQ of the real exhaust loop. Broadly reduce
        # inaudible bass, retain 500–2500 Hz texture, reject camera/road hiss.
        spectrum = np.fft.rfft(data)
        hz = np.fft.rfftfreq(len(data), 1.0 / sample_rate)
        # A smooth high shelf rather than a hard high-pass keeps some body.
        high = hz ** 4 / (hz ** 4 + 440. ** 4)
        low = 1. / np.sqrt(1. + (hz / (2500. if rpm <= 3000 else 3600.)) ** 8)
        data = np.fft.irfft(spectrum * (.10 + .90 * high) * low, n=len(data))
        rms = float(np.sqrt(np.mean(data * data)))
        # Level-match AFTER EQ, with a bounded boost for weak/poor loops.
        data = np.tanh(data * min(12.0, .45 / max(rms, 1.e-5))).astype(np.float32)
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
    self.coast = np.stack([_make_table(False, rpm) for rpm in SPEAKER_RPMS])
    self.power = np.stack([_make_table(True, rpm) for rpm in SPEAKER_RPMS])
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
    # Crossfade between adjacent RPM-voiced tables at the same engine phase.
    hi = np.clip(np.searchsorted(SPEAKER_RPMS, rpms, side="right"), 1, len(SPEAKER_RPMS) - 1)
    lo = hi - 1
    rfrac = (rpms - SPEAKER_RPMS[lo]) / (SPEAKER_RPMS[hi] - SPEAKER_RPMS[lo])
    def voiced(tables):
      a = tables[lo, base] + (tables[lo, nxt] - tables[lo, base]) * frac
      b = tables[hi, base] + (tables[hi, nxt] - tables[hi, base]) * frac
      return a + (b - a) * rfrac
    coast = voiced(self.coast)
    power = voiced(self.power)
    target_load = min(1.0, max(0.0, state.load))
    next_load = self.load + (target_load - self.load) * (1.0 - math.exp(-dt / .07))
    loads = np.linspace(self.load, next_load, frames)
    self.load = next_load
    tone = coast + (power - coast) * loads
    if self.recordings is not None:
      recorded = self.recordings.render(rpms, loads)
      # Preserve the captured growl; the synthesized, phase-coherent harmonics
      # provide an audible foundation when a recording loses level or pitch.
      blend = (.48 + .12 * np.clip((rpms - 3500.) / 3000., 0., 1.)) * np.clip((rpms - 1250.) / 750., 0., 1.)
      tone = tone * (1.0 - blend) + recorded * blend
    # Normalize the signal at constant virtual throttle, independent of RPM.
    # The tone is already speaker-voiced; this is an internal PCM estimate, not
    # microphone AGC. No feedback from cabin sound and no changes to stock gain.
    rms = float(np.sqrt(np.mean(tone * tone)))
    target_rms = (.024 + .012 * target_load) * min(1.0, max(0.0, state.cut))
    target_gain = min(.23, target_rms / max(rms, .07))
    next_gain = self.gain + (target_gain - self.gain) * (1.0 - math.exp(-dt / .065))
    gains = np.linspace(self.gain, next_gain, frames)
    self.gain = next_gain
    # Soft peak limiter at the previous maximum PCM level; never raise it.
    return (MAX_GAIN * np.tanh(tone * gains / MAX_GAIN)).astype(np.float32)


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
