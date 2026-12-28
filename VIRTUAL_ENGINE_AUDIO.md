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
  with phase-continuous flat-six synthesis for idle and gaps. The low-RPM
  revision emphasizes speaker-friendly harmonics and filters high-frequency
  hiss from the recorded loops. At 2,000 RPM coast, host PCM measurements
  showed +9.4 dB total RMS, +12.1 dB in the 200–1,000 Hz band, and -26.6 dB
  above 4 kHz, with the same peak gain ceiling. These are digital signal
  measurements, not calibrated on-device loudness. See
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

The switch is off by default in this revision. The old SSH flag
`/data/virtual_engine_audio_enabled` is intentionally ignored; upgrading users
must opt in again. The new setting uses its own local flag
`/data/virtual_engine_audio_v2_enabled`, with no change to the prebuilt Params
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
Do not consider this build road-validated. On-device warning playback,
resource load, actual speaker loudness and vehicle input availability must be
validated independently before considering any on-road use. Leave the feature
off in the meantime.

Tests (in an openpilot development environment):

```sh
pytest openpilot/selfdrive/ui/tests/test_virtual_engine.py openpilot/selfdrive/ui/tests/test_virtual_engine_callback.py openpilot/selfdrive/ui/tests/test_engine_audio_setting.py
```
