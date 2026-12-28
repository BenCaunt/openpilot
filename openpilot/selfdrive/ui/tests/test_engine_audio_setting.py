import ast
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from openpilot.selfdrive.ui.engine_audio_setting import engine_audio_enabled, set_engine_audio_enabled


def test_flag_default_off_and_reversible():
  with TemporaryDirectory() as tmpdir:
    old = Path(tmpdir) / "virtual_engine_audio_enabled"
    old.touch()
    v2 = Path(tmpdir) / "virtual_engine_audio_v2_enabled"
    v2.touch()
    flag = Path(tmpdir) / "virtual_engine_audio_v3_enabled"
    assert not engine_audio_enabled(flag)
    set_engine_audio_enabled(True, flag)
    assert engine_audio_enabled(flag)
    set_engine_audio_enabled(False, flag)
    assert not engine_audio_enabled(flag)
    set_engine_audio_enabled(False, flag)
    assert old.is_file() and v2.is_file()


def methods_from_settings(ui_state, flag):
  # Execute the actual stock-layout additions without importing raylib/hardware.
  # The production click callback must check UI state again, not just render state.
  path = Path(__file__).parents[1] / "layouts/settings/toggles.py"
  tree = ast.parse(path.read_text())
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "TogglesLayout")
  names = {"_can_enable_engine_audio", "_engine_audio_toggle_allowed", "_set_engine_audio"}
  cls.bases = []
  cls.body = [m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name in names]
  log = SimpleNamespace(PandaState=SimpleNamespace(PandaType=SimpleNamespace(unknown=0)))
  ns = {"ui_state": ui_state, "log": log, "engine_audio_enabled": lambda: engine_audio_enabled(flag),
        "set_engine_audio_enabled": lambda state: set_engine_audio_enabled(state, flag),
        "cloudlog": SimpleNamespace(exception=lambda *args: None)}
  exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), "exec"), ns)
  return ns["TogglesLayout"]


def test_ui_offroad_enable_and_onroad_disable():
  with TemporaryDirectory() as tmpdir:
    flag = Path(tmpdir) / "enabled"
    status = SimpleNamespace(started=True, ignition=True, panda_type=1,
                             sm=SimpleNamespace(alive={"deviceState": True, "pandaStates": True},
                                                valid={"deviceState": True, "pandaStates": True}))
    status.is_offroad = lambda: not status.started
    obj = methods_from_settings(status, flag)()
    switch = SimpleNamespace(state=False)
    switch.set_state = lambda value: setattr(switch, "state", value)
    switch.get_state = lambda: switch.state
    obj._engine_audio_toggle = SimpleNamespace(action_item=switch)

    assert not obj._engine_audio_toggle_allowed()
    obj._set_engine_audio(True)
    assert not engine_audio_enabled(flag) and not switch.state
    status.started = status.ignition = False
    status.sm.valid["pandaStates"] = False
    assert not obj._engine_audio_toggle_allowed()
    obj._set_engine_audio(True)
    assert not engine_audio_enabled(flag) and not switch.state
    status.sm.valid["pandaStates"] = True
    assert obj._engine_audio_toggle_allowed()
    obj._set_engine_audio(True)
    assert engine_audio_enabled(flag) and switch.state
    status.started = status.ignition = True
    assert obj._engine_audio_toggle_allowed()  # OFF remains possible on the stock settings screen
    obj._set_engine_audio(False)
    assert not engine_audio_enabled(flag) and not switch.state
    assert not obj._engine_audio_toggle_allowed()


def test_soundd_clears_pending_frame_on_flag_removal():
  # Execute the exact optional input branch, preserving the production eligible().
  path = Path(__file__).parents[1] / "soundd.py"
  tree = ast.parse(path.read_text())
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Soundd")
  thread = next(m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == "soundd_thread")
  branch = next(n for n in ast.walk(thread) if isinstance(n, ast.If)
                and ast.unparse(n.test) == "engine_sm is not None and self.virtual_engine is not None")
  code = compile(ast.Module(body=[branch], type_ignores=[]), str(path), "exec")

  class SubMaster(dict):
    def __init__(self, key, value):
      super().__init__({key: value})
      self.valid = {key: True}
      self.recv_time = {key: 9.95}

    def update(self, _):
      pass

  car = SimpleNamespace(canValid=True, canTimeout=False, gearShifter="drive", vEgo=3.,
                        aEgo=.3, gasPressed=True, doorOpen=False, seatbeltUnlatched=False,
                        parkingBrake=False, stockAeb=False, stockFcw=False, vehicleSensorsInvalid=False,
                        carNotReady=False)
  ss = SimpleNamespace(enabled=False, active=False, alertStatus="normal", alertSound="none")
  reset_count = []
  gearbox = SimpleNamespace(step=lambda *args: "new frame", reset=lambda: reset_count.append(1))
  obj = SimpleNamespace(current_alert=0, selfdrive_timeout_alert=False, virtual_engine=object(),
                        virtual_gearbox=gearbox, engine_frame=None, engine_holdoff=0.)
  with TemporaryDirectory() as tmpdir:
    flag = Path(tmpdir) / "enabled"
    env = {"self": obj, "engine_sm": SubMaster("carState", car), "sm": SubMaster("selfdriveState", ss),
           "time": SimpleNamespace(monotonic=lambda: 10.), "AudibleAlert": SimpleNamespace(none=0),
           "engine_audio_enabled": lambda: engine_audio_enabled(flag),
           "cloudlog": SimpleNamespace(exception=lambda *args: None)}
    set_engine_audio_enabled(True, flag)
    exec(code, env)
    assert obj.engine_frame == "new frame" and not reset_count
    set_engine_audio_enabled(False, flag)
    exec(code, env)
    assert obj.engine_frame is None and reset_count and obj.engine_holdoff == 10.5
