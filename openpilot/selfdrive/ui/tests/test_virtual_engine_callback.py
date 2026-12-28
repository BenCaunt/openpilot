import ast
from pathlib import Path
from types import SimpleNamespace
import time
import numpy as np
from openpilot.selfdrive.ui.virtual_engine import EngineSynth, EngineFrame


def callback_from_source():
  # Test the exact callback without loading device/hardware imports.
  tree = ast.parse((Path(__file__).parents[1] / "soundd.py").read_text())
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Soundd")
  method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "callback")
  ns = {"np": np, "time": time, "AudibleAlert": SimpleNamespace(none=0),
        "cloudlog": SimpleNamespace(warning=lambda *a: None)}
  exec(compile(ast.Module(body=[method], type_ignores=[]), "soundd_callback", "exec"), ns)
  return ns["callback"]


def mock_soundd(alert=0, stock=None, state=None, engine=True):
  return SimpleNamespace(current_alert=alert, pending_stop=False, selfdrive_timeout_alert=False,
                         virtual_engine=EngineSynth() if engine else None, engine_frame=state,
                         get_sound_data=lambda n: np.zeros(n, dtype=np.float32) if stock is None else stock.copy())


def test_alert_buffer_bit_exact_even_when_engine_enabled():
  cb = callback_from_source()
  stock = np.linspace(-1, 1, 4096, dtype=np.float32)
  obj = mock_soundd(alert=1, stock=stock, state=EngineFrame(7000, 1, 1, time.monotonic()))
  output = np.empty((4096, 1), dtype=np.float32)
  cb(obj, output, 4096, None, None)
  np.testing.assert_array_equal(output[:, 0], stock)


def test_off_stale_and_silent_alert_blocks_never_emit_engine():
  cb = callback_from_source()
  fresh = EngineFrame(7000, 1, 1, time.monotonic())
  stale = EngineFrame(7000, 1, 1, time.monotonic() - 1)
  for obj in (mock_soundd(state=fresh, engine=False), mock_soundd(state=stale),
              mock_soundd(alert=1, state=fresh), mock_soundd(state=None)):
    output = np.ones((4096, 1), dtype=np.float32)
    cb(obj, output, 4096, None, None)
    assert np.all(output == 0)


def test_engine_error_leaves_stock_silence_and_disables_it():
  cb = callback_from_source()
  obj = mock_soundd(state=EngineFrame(4500, .7, 1, time.monotonic()))
  def fail(*a):
    raise RuntimeError("injected")
  obj.virtual_engine.render = fail
  output = np.ones((4096, 1), dtype=np.float32)
  cb(obj, output, 4096, None, None)
  assert np.all(output == 0) and obj.virtual_engine is None


def test_valid_manual_state_has_nonzero_sound():
  cb = callback_from_source()
  obj = mock_soundd(state=EngineFrame(4500, .7, 1, time.monotonic()))
  output = np.zeros((4096, 1), dtype=np.float32)
  cb(obj, output, 4096, None, None)
  assert np.any(output != 0)


def test_alert_arriving_during_render_discards_engine_block():
  cb = callback_from_source()
  obj = mock_soundd(state=EngineFrame(4500, .7, 1, time.monotonic()))
  before = obj.virtual_engine.render
  def alert_during_render(*args):
    rendered = before(*args)
    obj.current_alert = 1
    return rendered
  obj.virtual_engine.render = alert_during_render
  output = np.ones((4096, 1), dtype=np.float32)
  cb(obj, output, 4096, None, None)
  assert np.all(output == 0)
  # The next callback renders the stock alert buffer identically. This is
  # a host test, not a measurement of the device's queued output latency.
  stock = np.linspace(-.5, .5, 4096, dtype=np.float32)
  obj.get_sound_data = lambda n: stock.copy()
  cb(obj, output, 4096, None, None)
  np.testing.assert_array_equal(output[:, 0], stock)
