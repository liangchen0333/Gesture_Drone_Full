import copy
import gc
import importlib.util
import json
from pathlib import Path
import queue
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("gesture_panel", Path(__file__).with_name("app.py"))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class FakeSerial:
    def __init__(self, **kwargs):
        self.input = queue.Queue()
        self.writes = []
        self.opened = False
        self.in_waiting = 0
        self.port = None
        self.age = 25
        self.hb = 1
        self.armed = 0

    def open(self):
        self.opened = True

    def close(self):
        self.opened = False

    def read(self, count):
        try:
            return self.input.get(timeout=.03)
        except queue.Empty:
            return b""

    def write(self, data):
        self.writes.append(data)
        if data == b"STATUS\r\n":
            self.input.put(f"state=GROUNDED wifi=1 hb={self.hb} armed={self.armed} action=STOP ax_age={self.age} configured=1\r\n".encode())
        if data.startswith(b"\x03"):
            self.input.put(b"LIVE_STOPPED frames=2\r\nsh-5.1# ")
        if data.startswith(b"test -x "):
            self.input.put(b"\r\nPANEL_READY\r\nsh-5.1# ")
        if data.startswith(b"/tmp/ncnn/tracking_bench"):
            mode = "UART" if b"/dev/ttyPS1" in data else "DRY_RUN"
            self.input.put(f"\r\nCOMMAND_MODE {mode}\r\n[COMMAND] output={mode} action=STOP\r\n".encode())
        if data == b"ENABLE\r\n":
            self.input.put(b"[SESSION] enabled output=1; release V before triggering\r\n")
        return len(data)


class CoreTests(unittest.TestCase):
    def test_relative_settings_follow_bundle_without_becoming_absolute(self):
        with tempfile.TemporaryDirectory() as directory:
            panel = Path(directory, 'panel')
            panel.mkdir()
            settings = {'project': '../ax'}
            with patch.object(app, 'HERE', panel):
                self.assertEqual(app.config_path(settings, 'project'), Path(directory, 'ax').resolve())
            self.assertEqual(settings['project'], '../ax')

    def test_enable_boundary(self):
        s = app.parse_fields("state=GROUNDED wifi=1 hb=1 armed=0 action=STOP ax_age=349 configured=1")
        self.assertTrue(app.enable_ready(s))
        for key, value in (("ax_age", "350"), ("hb", "0"), ("wifi", "0"), ("armed", "1"), ("configured", "0")):
            self.assertFalse(app.enable_ready(dict(s, **{key: value})))
        self.assertFalse(app.enable_ready({}))

    def test_throttle_rewrite_preserves_unrelated_settings(self):
        source = "#define KEEP_ME 350U\n#define FLIGHT_LAND_MS 3000U\n" + "\n".join(f"#define {n} 0.15f // old" for n in app.THROTTLE_NAMES)
        updated = app.throttle_source(source, (27, 18, 15, 15), "1.5")
        self.assertIn("#define KEEP_ME 350U", updated)
        self.assertIn("FLIGHT_TAKEOFF_THROTTLE 0.270000f", updated)
        self.assertIn("FLIGHT_HOVER_THROTTLE 0.180000f", updated)
        self.assertIn("FLIGHT_LAND_THROTTLE 0.150000f", updated)
        self.assertIn("FLIGHT_LAND_MS 1500U", updated)
        self.assertNotIn("// old", updated)
        with self.assertRaises(ValueError):
            app.throttle_source(source + "\n#define FLIGHT_LAND_THROTTLE 0.1f", (27, 18, 15, 15), "3")
        with self.assertRaises(ValueError):
            app.throttle_source(source + "\n#define FLIGHT_LAND_MS 5000U", (27, 18, 15, 15), "3")

    def test_landing_duration_units_and_bounds(self):
        for seconds, expected in (("0.1", 100), ("1.5", 1500), ("3", 3000), ("60", 60000)):
            self.assertEqual(app.landing_ms(seconds), expected)
        for invalid in ("0", "-1", "0.01", "60.1", "nan", "inf", "abc"):
            with self.assertRaises(ValueError):
                app.landing_ms(invalid)

    def test_motion_percent_units_gain_and_unrelated_settings(self):
        source = "#define KEEP 42\n#define FLIGHT_TAKEOFF_THROTTLE 0.27f\n" + "\n".join(f"#define {n} 0.07f" for n in app.MOTION_NAMES)
        updated = app.motion_source(source, (6, 4, 3, 1.5, 1))
        for name, value in zip(app.MOTION_NAMES, ("0.060000", "0.040000", "0.030000", "1.500000", "1.000000")):
            self.assertIn(f"{name} {value}f", updated)
        self.assertIn("#define KEEP 42", updated)
        self.assertIn("FLIGHT_TAKEOFF_THROTTLE 0.27f", updated)
        with self.assertRaises(ValueError):
            app.motion_source(source + "\n#define FLIGHT_MOVE_ROLL 0.1f", (6, 4, 3, 1.5, 1))
        with self.assertRaises(ValueError):
            app.motion_source("", (6, 4, 3, 1.5, 1))

    def test_motion_parameter_validation(self):
        for values in ((-1,7,5,1.25,1),(7,101,5,1.25,1),(7,7,0,1.25,1),(7,7,5,0,1),(7,7,5,1.25,5),(7,7,5,float("nan"),1),(7,7,5,1.25)):
            with self.assertRaises(ValueError):
                app.motion_values(values)

    def test_input_rejection(self):
        for values in ((float("nan"), 18, 15, 15), (27, 18, 20, 15), (101, 18, 15, 15), (27, 18, 15, 0)):
            with self.assertRaises(ValueError):
                app.throttle_values(values)
        for values in (("inf", "0"), ("4", "0"), ("0;reboot", "0")):
            with self.assertRaises(ValueError):
                app.imu_commands(values)
        self.assertEqual(app.imu_commands((".005", "-.01")), ["p IMU_ROT_ROLL 0.005", "p IMU_ROT_PITCH -0.01"])

    def test_serial_acknowledgement_and_release(self):
        lines = []
        link = app.SerialLink("WeAct", FakeSerial, lambda *args: lines.append(args))
        link.open("FAKE12")
        handle = link.handle
        self.assertTrue(handle.dtr)
        link.send("STATUS")
        self.assertTrue(link.wait_for(lambda s: "configured=1" in s, 1))
        link.clear()
        self.assertFalse(link.wait_for(lambda s: "configured=1" in s, .04))
        with self.assertRaises(ValueError):
            link.send("STATUS\nENABLE")
        self.assertEqual(handle.writes, [b"STATUS\r\n"])
        link.close()
        self.assertFalse(handle.opened)
        self.assertFalse(link.thread.is_alive())


def usb_port(device, serial="board-A", vid=0x303a, pid=0x1001, interface=None):
    return SimpleNamespace(device=device, serial_number=serial, vid=vid, pid=pid,
                           interface=interface, description="USB serial")


class PortMatchingTests(unittest.TestCase):
    def test_com_renumbering_same_usb_device(self):
        identity = app.usb_identity(usb_port("COM12"))
        self.assertEqual(app.match_usb_ports([usb_port("COM23")], {"WeAct": identity}), {"WeAct": "COM23"})

    def test_same_usb_model_different_device_is_not_guessed(self):
        identity = app.usb_identity(usb_port("COM12"))
        self.assertEqual(app.match_usb_ports([usb_port("COM23", "other")], {"WeAct": identity}), {})

    def test_ambiguous_or_missing_serial_is_not_matched(self):
        identity = app.usb_identity(usb_port("COM12"))
        self.assertEqual(app.match_usb_ports([usb_port("COM23"), usb_port("COM24")], {"WeAct": identity}), {})
        self.assertIsNone(app.usb_identity(usb_port("COM23", None)))
        self.assertEqual(app.match_usb_ports([usb_port("COM23")], {"WeAct": identity, "飞控": identity}), {})

    def test_interface_and_vid_are_part_of_identity(self):
        identity = app.usb_identity(usb_port("COM12", interface="UART"))
        self.assertEqual(app.match_usb_ports([usb_port("COM23", interface="JTAG")], {"AX7020": identity}), {})
        self.assertEqual(app.match_usb_ports([usb_port("COM23", vid=1)], {"AX7020": identity}), {})


class UiTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        settings = json.loads(Path(__file__).with_name("settings.example.json").read_text(encoding="utf-8"))
        settings["ports"] = {"AX7020": "COM11", "WeAct": "COM12", "飞控": "COM6"}
        settings.pop('bundle_root', None)  # Unit tests never create real drive aliases.
        self.tempdir = tempfile.TemporaryDirectory()
        test_home = Path(self.tempdir.name, "panel")
        test_home.mkdir()
        self.here_patch = patch.object(app, "HERE", test_home)
        self.here_patch.start()
        settings["weact_sketch"] = self.tempdir.name
        fixture = "\n".join(f"#define {name} {value}f" for name, value in zip(app.THROTTLE_NAMES, (.27, .18, .15, .15)))
        fixture += "\n" + "\n".join(f"#define {n} {value}f" for n, value in zip(app.MOTION_NAMES, (.07, .07, .05, 1.25, 1.0)))
        Path(self.tempdir.name, "flight_config.h").write_text(fixture + "\n#define FLIGHT_LAND_MS 3000U\n", encoding="utf-8")
        self.panel = app.Panel(self.root, settings=copy.deepcopy(settings), serial_factory=FakeSerial)

    def tearDown(self):
        self.panel.closing = True
        for link in self.panel.links.values():
            link.close()
        for identifier in self.root.tk.call("after", "info"):
            self.root.after_cancel(identifier)
        self.root.destroy()
        for handler in self.panel.logger.handlers[:]:
            handler.close()
            self.panel.logger.removeHandler(handler)
        self.here_patch.stop()
        self.tempdir.cleanup()
        self.panel = None
        self.root = None
        gc.collect()  # Tk objects must be reclaimed on the main thread.

    def test_usb_remember_and_refresh_are_passive(self):
        self.panel.list_ports = lambda: [usb_port("COM12")]
        self.panel.ports["WeAct"].set("COM12")
        with patch.object(app, "atomic_text") as save:
            self.panel.remember_ports()
            save.assert_called_once()
        self.panel.list_ports = lambda: [usb_port("COM23")]
        self.panel.refresh_ports()
        self.assertEqual(self.panel.ports["WeAct"].get(), "COM23")
        self.assertFalse(any(link.connected for link in self.panel.links.values()))
        self.assertIsNone(self.panel.mode)
        self.panel.list_ports = lambda: []
        self.panel.refresh_ports()
        self.assertEqual(self.panel.ports["WeAct"].get(), "")

    def test_usb_refresh_preserves_connected_and_manual_choices(self):
        self.panel.settings["usb_devices"] = {"WeAct": app.usb_identity(usb_port("COM12"))}
        self.panel.list_ports = lambda: [usb_port("COM23")]
        self.panel.ports["WeAct"].set("COM99")
        self.panel.manual_ports.add("WeAct")
        self.panel.refresh_ports()
        self.assertEqual(self.panel.ports["WeAct"].get(), "COM99")
        self.panel.manual_ports.clear()
        self.panel.links["WeAct"].open("FAKE12")
        self.panel.refresh_ports()
        self.assertEqual(self.panel.ports["WeAct"].get(), "COM99")

    def test_close_stale_armed_disconnected_can_confirm_exit(self):
        self.panel.mode = "control"
        self.panel.status = {"armed": "1", "wifi": "0", "hb": "0"}
        self.panel.status_at = time.monotonic() - 30
        with patch.object(app.messagebox, "askyesno", return_value=True) as confirm, patch.object(app.threading, "Thread") as worker, patch.object(self.panel, "stop_ax") as stop:
            self.panel.on_close()
            confirm.assert_called_once()
            worker.call_args.kwargs["target"]()
            stop.assert_not_called()
        self.assertTrue(self.panel.exit_requested)
        self.assertIn(("close",), list(self.panel.events.queue))

    def test_close_cancel_does_not_change_links_or_start_cleanup(self):
        self.panel.mode = "control"
        with patch.object(app.messagebox, "askyesno", return_value=False), patch.object(app.threading, "Thread") as worker:
            self.panel.on_close()
            worker.assert_not_called()
        self.assertFalse(self.panel.exit_requested)
        self.assertFalse(self.panel.busy)

    def test_close_unconfirmed_board_stop_does_not_trap_window(self):
        self.panel.mode = "preview"
        self.panel.links["AX7020"].open("FAKE11")
        with patch.object(app.threading, "Thread") as worker, patch.object(self.panel, "stop_ax", side_effect=RuntimeError("no reply")):
            self.panel.on_close()
            worker.call_args.kwargs["target"]()
        self.assertFalse(self.panel.links["AX7020"].connected)
        self.assertIn(("close",), list(self.panel.events.queue))

    def test_close_busy_requires_confirmation_and_skips_board_commands(self):
        self.panel.busy = True
        self.panel.mode = "preview"
        with patch.object(app.messagebox, "askyesno", return_value=True), patch.object(app.threading, "Thread") as worker, patch.object(self.panel, "stop_ax") as stop:
            self.panel.on_close()
            worker.call_args.kwargs["target"]()
            stop.assert_not_called()
            self.panel.on_close()
            self.assertEqual(worker.call_count, 1)
        self.assertIn(("close",), list(self.panel.events.queue))

    def test_startup_has_no_device_side_effects(self):
        self.root.update_idletasks()
        self.assertFalse(self.panel.maintenance.get())
        self.assertFalse(any(link.connected for link in self.panel.links.values()))
        self.assertIsNone(self.panel.mode)
        self.assertEqual(len(self.panel.port_boxes), 3)
        self.assertEqual([v.get() for v in self.panel.oil_vars], ["27", "18", "15", "15"])
        self.assertEqual(self.panel.land_seconds.get(), "3")
        self.assertEqual([v.get() for v in self.panel.motion_vars], ["7", "7", "5", "1.25", "1"])

    def test_maintenance_guard_precedes_any_write(self):
        with self.assertRaises(RuntimeError):
            self.panel.write_imu(("0", "0"), False)
        with self.assertRaises(RuntimeError):
            self.panel.flash_weact((27, 18, 15, 15), "3", False, self.panel.settings["ports"])
        with self.assertRaises(RuntimeError):
            self.panel.initialize_ax(False, self.panel.settings["ports"])
        with self.assertRaises(ValueError):
            self.panel.validate_selection({"AX7020": "COM11", "WeAct": "COM11", "飞控": "COM6"})

    def test_weact_status_is_fresh_and_no_enable_is_implicit(self):
        with patch.object(app, "atomic_text"):
            self.panel.connect("WeAct")
        link = self.panel.links["WeAct"]
        status = self.panel.weact_status()
        self.assertTrue(app.enable_ready(status))
        self.assertEqual(set(link.handle.writes), {b"STATUS\r\n"})

    def test_stop_waits_for_board_acknowledgement(self):
        self.panel.links["AX7020"].open("FAKE11")
        self.panel.mode = "preview"
        self.panel.stop_ax()
        self.assertIsNone(self.panel.mode)

    def test_prepare_is_preview_and_enable_is_an_explicit_transition(self):
        with patch.object(app, "atomic_text"), patch.object(self.panel, "camera"):
            self.panel.prepare(self.panel.settings["ports"])
            ax = self.panel.links["AX7020"].handle
            weact = self.panel.links["WeAct"].handle
            self.assertIn(b"/tmp/ncnn/tracking_bench /tmp/ncnn live 10 1 0 -\r\n", ax.writes)
            self.assertNotIn(b"ENABLE\r\n", weact.writes)
            self.assertEqual(self.panel.mode, "preview")
            self.panel.enable_control(self.panel.settings["ports"])
            self.assertIn(b"/tmp/ncnn/tracking_bench /tmp/ncnn live 10 1 0 /dev/ttyPS1\r\n", ax.writes)
            self.assertIn(b"ENABLE\r\n", weact.writes)
            self.assertEqual(self.panel.mode, "control")

    def test_initialization_propagates_selected_ax_port(self):
        selection = dict(self.panel.settings["ports"], AX7020="COM15")
        with patch.object(app, "atomic_text"), patch.object(self.panel, "run_process") as process:
            self.panel.initialize_ax(True, selection)
        self.assertEqual(process.call_args.kwargs["env"]["AX7020_PORT"], "COM15")
        self.assertEqual(self.panel.links["AX7020"].handle.port, "COM15")

    def test_no_heartbeat_does_not_start_control_or_enable(self):
        with patch.object(app, "atomic_text"):
            self.panel.connect("WeAct")
        handle = self.panel.links["WeAct"].handle
        handle.hb = 0
        with self.assertRaises(RuntimeError):
            self.panel.enable_control(self.panel.settings["ports"])
        self.assertNotIn(b"ENABLE\r\n", handle.writes)
        self.assertFalse(self.panel.links["AX7020"].connected)

    def test_armed_status_blocks_maintenance_even_if_checkbox_is_checked(self):
        with patch.object(app, "atomic_text"):
            self.panel.connect("WeAct")
        self.panel.links["WeAct"].handle.armed = 1
        with patch.object(app, "atomic_text") as write, patch.object(self.panel, "run_process") as process:
            with self.assertRaises(RuntimeError):
                self.panel.flash_weact((27, 18, 15, 15), "3", True, self.panel.settings["ports"])
            write.assert_not_called()
            process.assert_not_called()

    def test_initialization_can_recover_an_unresponsive_linux_console(self):
        with patch.object(app, "atomic_text"), patch.object(self.panel, "stop_ax", side_effect=RuntimeError("no shell")), patch.object(self.panel, "run_process") as process:
            self.panel.initialize_ax(True, self.panel.settings["ports"])
        process.assert_called_once()

    def test_duration_reaches_firmware_and_profile_without_auto_enable(self):
        self.panel.project = Path(self.tempdir.name, "project")
        (self.panel.project / "results").mkdir(parents=True)
        build = self.panel.project / "build_support/weact_low_throttle"
        build.mkdir(parents=True)
        (build / "GestureFlightBridge.ino.bin").write_bytes(b"mock firmware")
        def connect_fake(role):
            self.panel.links[role].open(self.panel.settings["ports"][role])
        with patch.object(self.panel, "run_process", side_effect=[0, 4, 0]), patch.object(self.panel, "connect", side_effect=connect_fake):
            self.panel.flash_weact((27, 18, 15, 15), "1.5", True, self.panel.settings["ports"], (6, 4, 3, 1.5, 1))
        source = Path(self.tempdir.name, "flight_config.h").read_text(encoding="utf-8")
        profile = json.loads((self.panel.project / "results/weact_throttle_profile.json").read_text(encoding="utf-8"))
        self.assertIn("FLIGHT_LAND_MS 1500U", source)
        self.assertEqual(profile["land_duration_ms"], 1500)
        self.assertIn("FLIGHT_MOVE_ROLL 0.060000f", source)
        self.assertIn("FLIGHT_MOVE_PITCH 0.040000f", source)
        self.assertIn("FLIGHT_POSITION_X_GAIN 1.500000f", source)
        self.assertEqual(profile["translation"]["rate_percent_per_second"], 3)
        self.assertIn("FLIGHT_TAKEOFF_THROTTLE 0.270000f", source)
        self.assertTrue(profile["uploaded"] and profile["boot_status_confirmed"])
        self.assertNotIn(b"ENABLE\r\n", self.panel.links["WeAct"].handle.writes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
