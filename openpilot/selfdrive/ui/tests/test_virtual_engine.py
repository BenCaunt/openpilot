from types import SimpleNamespace
import math
import time
import numpy as np
from openpilot.selfdrive.ui.virtual_engine import (
  VirtualGearbox, EngineSynth, EngineFrame, eligible, IDLE, REDLINE, MAX_GAIN,
)


def mps(mph):
  return mph / 2.236936


def test_gearbox_upshift_lift_downshift_and_bounds():
  g = VirtualGearbox()
  assert g.step(0, False, 0, 0).rpm == IDLE
  before = g.step(mps(16), True, 1, 1)
  after = g.step(mps(18), True, 1, 2)
  assert after.rpm < before.rpm and after.cut < 1
  # 18 mph is inside a safe virtual 1st-gear rev-match envelope.
  lift = g.step(mps(18), False, -.4, 3)
  assert lift.rpm > after.rpm
  for i in range(100):
    state = g.step(mps(i), True, 2, i + 4)
    assert IDLE <= state.rpm <= REDLINE
  assert g.gear == 4


def test_render_float32_bounded_phase_continuity():
  e = EngineSynth()
  a = e.render(4096, EngineFrame(6200, .9, 1, 1))
  b = e.render(4096, EngineFrame(6200, .9, 1, 2))
  assert a.dtype == np.float32 and b.dtype == np.float32
  assert len(a) == len(b) == 4096
  assert np.isfinite(a).all() and np.isfinite(b).all()
  assert np.max(np.abs(np.r_[a, b])) <= MAX_GAIN + 1e-6
  assert abs(float(a[-1] - b[0])) < .035
  assert np.any(b != 0)
  assert np.all(e.render(4096, EngineFrame(float('nan'), .5, 1, 2)) == 0)
  e.mute()
  assert e.gain == 0


def test_eligible_fails_closed():
  car = SimpleNamespace(canValid=True, canTimeout=False, gearShifter="drive",
                        vEgo=mps(20), aEgo=.5, doorOpen=False, seatbeltUnlatched=False,
                        parkingBrake=False, stockAeb=False, stockFcw=False,
                        vehicleSensorsInvalid=False, carNotReady=False)
  ss = SimpleNamespace(enabled=False, active=False, alertStatus="normal", alertSound="none")
  assert eligible(car, ss, True, True, 1, .95, .95)
  assert not eligible(car, ss, False, True, 1, .95, .95)
  assert not eligible(car, ss, True, True, 1, .7, .95)
  assert not eligible(car, ss, True, True, 1, .95, .7)
  for attr, bad in (("canValid", False), ("canTimeout", True), ("stockAeb", True),
                    ("stockFcw", True), ("gearShifter", "reverse"), ("vEgo", mps(71)),
                    ("vEgo", float("nan")), ("doorOpen", True), ("parkingBrake", True)):
    assert not eligible(SimpleNamespace(**(vars(car) | {attr: bad})), ss, True, True, 1, .95, .95)
  for attr, bad in (("enabled", True), ("active", True), ("alertStatus", "critical"), ("alertSound", "engage")):
    assert not eligible(car, SimpleNamespace(**(vars(ss) | {attr: bad})), True, True, 1, .95, .95)


def test_recordings_present_and_synth_only_fallback():
  actual = EngineSynth()
  synthetic = EngineSynth(use_recordings=False)
  assert actual.recordings is not None and synthetic.recordings is None
  for rpm in (1100, 2000, 3100, 4500, 8000, 8600):
    state = EngineFrame(rpm, .7, 1, 1)
    a = actual.render(4096, state)
    b = synthetic.render(4096, state)
    assert np.isfinite(a).all() and np.isfinite(b).all()
    if rpm > 2000:
      assert not np.allclose(a, b)


def test_low_rpm_speaker_band_and_hiss():
  # Hold representative idle/coast and light-throttle states long enough to
  # measure the steady PCM. No car data or audio output device is needed.
  for rpm in (1100, 1800, 2000, 2500, 3000):
    synth = EngineSynth()
    state = EngineFrame(rpm, .16, 1, 0)
    audio = np.concatenate([synth.render(4096, state) for _ in range(18)])[48000:]
    f = np.fft.rfftfreq(len(audio), 1.0 / synth.sample_rate)
    spectrum = np.fft.rfft(audio * np.hanning(len(audio)))
    energy = np.abs(spectrum) ** 2
    # This is a digital signal proxy for clarity on the small speaker, not
    # a claim about actual device SPL or the cabin masking of warning audio.
    rms = float(np.sqrt(np.mean(audio ** 2)))
    speaker = energy[(f >= 100) & (f < 1000)].sum()
    hiss = energy[f >= 4000].sum()
    assert rms >= .013
    assert speaker >= .50 * energy.sum()
    assert hiss <= .015 * energy.sum()
    assert np.max(np.abs(audio)) <= MAX_GAIN + 1e-6


def test_normalized_speaker_band_across_rev_range():
  # Same RPM hold, same load, same gain ceiling, in both the real-loop and
  # fallback synthesizers. This is a PCM band-power proxy, not measured SPL.
  for recordings in (True, False):
    for load in (.16, .70):
      levels = []
      for rpm in (1100, 1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000, 6000, 7000, 8000, 8600):
        synth = EngineSynth(use_recordings=recordings)
        state = EngineFrame(rpm, load, 1, 0)
        audio = np.concatenate([synth.render(4096, state) for _ in range(26)])[48000:]
        f = np.fft.rfftfreq(len(audio), 1.0 / synth.sample_rate)
        energy = np.abs(np.fft.rfft(audio * np.hanning(len(audio)))) ** 2
        mid = energy[(f >= 500) & (f < 4000)].sum() / energy.sum()
        level = 20 * np.log10(np.sqrt(np.mean(audio ** 2) * mid))
        levels.append(level)
        assert mid >= .50
        assert np.max(np.abs(audio)) <= MAX_GAIN + 1e-6
      assert max(levels) - min(levels) <= 5.0, (recordings, load, levels)


def test_virtual_shift_cut_and_recovery():
  synth = EngineSynth()
  def steady(cut):
    x = np.concatenate([synth.render(4096, EngineFrame(4500, .7, cut, 0)) for _ in range(12)])
    return np.sqrt(np.mean(x[24000:] ** 2))
  before = steady(1.)
  during = steady(.32)
  after = steady(1.)
  assert during < .60 * before
  assert .80 * before < after < 1.20 * before
