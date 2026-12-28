# Virtual GT3 RS audio · experimental comma 3X build

This branch is based exactly on comma.ai's stable **openpilot 1.0**
`release-tizi` commit
[4cbaf87aa42dba546c8b9cc019bf1a6a6733d2e7](https://github.com/commaai/openpilot/commit/4cbaf87aa42dba546c8b9cc019bf1a6a6733d2e7).
It is a research prototype with no road or device validation.

## What it does

- Reads existing `carState` (vehicle speed, pedal pressed, longitudinal
  acceleration) and the existing `selfdriveState`. No CAN sends, vehicle
  commands, actuator writes, changed driving model, safety settings, or
  changes to the manager, firmware, calibration, steering or braking.
- Five shortened virtual gears over 0–70 mph, idle at 1,100 RPM, maximum 8,600 RPM.
  Automatic upshifts, short audio-only upshift cut, rev-match blip and a lower
  virtual gear when lifting if the lower gear won't exceed the virtual redline.
  The stable schema supplies a pedal boolean, not pedal position; acceleration
  estimates load. The real EV drivetrain is unaffected.
- Fourteen recorded GT3 RS exhaust loops on/off throttle at 2–8k RPM, blended
  with phase-continuous flat-six synthesis for idle and gaps. V3 voices the
  harmonics and filters/level-matches the real loops for small speakers, with
  a soft peak limiter at the original 0.075 full-scale cap. In host PCM tests,
  the stock engage chime concentrated about 90% of its energy in 500–4,000 Hz.
  At constant load, the V2 engine's energy in that band fell about 10.6 dB
  from 2,000 to 4,500 RPM; V3 changes it by only -0.4 dB (load 0.70). Across
  1,100–8,600 RPM, V3 varies by 3.3–3.5 dB across sampled RPM holds at two
  fixed loads, versus 10.9–11.4 dB in V2. These are band-limited digital
  metrics, not a calibrated 3X frequency response or an SPL guarantee. See
  [recording attribution](openpilot/selfdrive/ui/virtual_engine_samples/CREDITS.md).
  Uses the existing 48 kHz mono output, not the car's stereo.
- Low PCM gain, hard mute outside manual Drive, above 70 mph, on
  invalid/stale inputs, engaged/active openpilot, known vehicle warnings,
  or any audible alert. Original alerts are rendered first and never mixed
  with engine audio. Optional errors disable the effect. Actual sound
  pressure and end-to-end timing are device-dependent.

## Preview without a car

From this checkout with Python 3 and NumPy:

```sh
PYTHONPATH=. python -m openpilot.selfdrive.ui.virtual_engine_demo /tmp/gt3rs.wav
```

This generates 20 seconds from synthetic speed/pedal data; none is recorded
from a user. Audition it with any normal media player. `--synth-only` is a
comparison version. The demo boosts the volume for listening; the device
doesn't.

## Experimental install (parked only)

This is on the stable **comma 3X** prebuilt release, not comma four. In setup,
the custom software URL resolves to this branch:

```
installer.comma.ai/BenCaunt/gt3rs-audio-tizi
```

Already on this branch? While powered off, use **Settings → Software →
Download (Check/Download) → Install Update** when the update appears. The
existing target branch should remain `gt3rs-audio-tizi`; no reinstall or SSH
is intended. Actual device updater behavior has not been verified.

This is not a comma.ai-approved release. The engine feature is **off by
default**, even after installing. Do not use this test build for road driving
until the audio output, existing warning sounds and on-device resource use
have been validated. Do not install or configure while moving. Preserve
your previous configuration and know how to restore official openpilot.

For a controlled bench-only test, open **Settings → Toggles → Virtual GT3
Engine Sound** while the car is powered off and connected to the device.
Turn the switch on to opt in. It takes effect when soundd next starts (normally
on the next ignition cycle; if soundd is already running in driver-view mode,
restart it through a normal parked reboot). No SSH needed.

The switch is off by default in this revision. The V1 SSH flag and V2 flag
`/data/virtual_engine_audio_v2_enabled` are intentionally ignored; upgrading users
must opt in again. The current setting uses its own local flag
`/data/virtual_engine_audio_v3_enabled`, with no change to the prebuilt Params
registry or manager lifecycle.

To turn it off, use the same switch in the stock Settings screen. OFF is
available whenever the switch is ON; enabling requires valid powered-off
vehicle status. Disabling removes the flag immediately; running soundd checks
it at 20 Hz and discards its pending engine frame, so no reboot is required
to disable (an already queued audio block may still finish). Do not interact
with the screen while driving; pull over to make changes.

The live effect does not play in Park, Reverse, or while engaged; the safe
way to audition the synthesis first is the offline demo above. No commands
to fake or publish vehicle inputs are included. A failed or missing optional
module leaves stock alerts as the only output. To restore official release
software, turn the feature off and use the normal uninstall/setup workflow
with `openpilot.comma.ai`. Reinstallation can reset settings; back up what
you need.

## Validation and limitations

Tests exercise the virtual gearbox, bounded output and sample assets, input
gates, and the actual callback function extracted from this branch, with mock
stock alert data. These are host tests, not capnp integration or device tests.
The callback is still in the same process that plays safety warnings. Even
though it leaves stock alert arbitration and samples intact, a crash, scheduling
latency, or acoustic masking is possible and cannot be ruled out by mocks.
The stock microphone-derived alert gain may also pick up engine playback
before an alert; unchanged alert samples do not establish identical acoustic
warning levels. No amplifier registers or upstream gain behavior are changed.
Validate with the device isolated from driving: compare stock, fork-off, and
fork-on warning onset and level at the same external ambient sound, after
silence versus sustained demonstration audio; verify underruns and actual
toggle-off latency.
Do not consider this build road-validated. On-device warning playback,
resource load, actual speaker loudness and vehicle input availability must be
validated independently before considering any on-road use. Leave the feature
off in the meantime.

Tests (in an openpilot development environment):

```sh
pytest openpilot/selfdrive/ui/tests/test_virtual_engine.py openpilot/selfdrive/ui/tests/test_virtual_engine_callback.py openpilot/selfdrive/ui/tests/test_engine_audio_setting.py
```
