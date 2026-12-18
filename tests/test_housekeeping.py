import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


loader = importlib.machinery.SourceFileLoader("gala_housekeeping", str(Path(__file__).resolve().parents[1] / "bin/gala"))
spec = importlib.util.spec_from_loader(loader.name, loader)
gala = importlib.util.module_from_spec(spec)
loader.exec_module(gala)


class ReaperTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.now = 1800000000
        self.queue = SimpleNamespace(lock=threading.Condition(), current=None, waiting=[], snapshot=lambda: [])
        for target, value in (("sys.platform", "darwin"), ("time.time", self.now)):
            mock = patch.object(gala.sys, "platform", value) if target == "sys.platform" else patch.object(gala.time, "time", return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def device(self, index, age):
        return {"udid": f"00000000-0000-0000-0000-{index:012d}", "name": "test device", "state": "Booted",
                "lastBootedAt": gala.dt.datetime.fromtimestamp(self.now - age, gala.dt.timezone.utc).isoformat()}

    def test_mocked_simctl_shuts_down_only_devices_booted_for_12_hours(self):
        old, recent = self.device(1, gala.SIMULATOR_MAX_AGE), self.device(2, gala.SIMULATOR_MAX_AGE - 1)
        listed = SimpleNamespace(stdout=json.dumps({"devices": {"iOS": [old, recent]}}))
        with patch.object(gala, "checked", return_value=listed), \
                patch.object(gala.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as shutdown, \
                patch.object(gala, "process_snapshot", return_value=[]), contextlib.redirect_stdout(io.StringIO()) as log:
            gala.reap_idle_resources(self.root, self.queue)
        shutdown.assert_called_once_with(["xcrun", "simctl", "shutdown", old["udid"]],
                                         capture_output=True, text=True, timeout=30, check=False)
        self.assertIn(old["udid"], log.getvalue())
        self.assertEqual(list(json.loads((self.root / "reaper-state.json").read_text())["simulators"]), [recent["udid"]])

    def test_busy_queue_and_publish_prevent_any_resource_changes(self):
        with patch.object(gala, "reap_resources_locked") as reap:
            self.queue.current = "running-job"
            gala.reap_idle_resources(self.root, self.queue)
            self.queue.current = None
            self.queue.waiting = ["queued-job"]
            gala.reap_idle_resources(self.root, self.queue)
            self.queue.waiting = []
            with gala.PUBLISH_LOCK:
                gala.reap_idle_resources(self.root, self.queue)
            reap.assert_not_called()

    def test_unknown_boot_time_is_recorded_then_expires_after_12_hours(self):
        device = self.device(1, 0)
        del device["lastBootedAt"]
        with patch.object(gala, "booted_simulators", return_value=[device]), \
                patch.object(gala, "process_snapshot", return_value=[]), \
                patch.object(gala.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as shutdown, \
                contextlib.redirect_stdout(io.StringIO()):
            gala.reap_idle_resources(self.root, self.queue)
            shutdown.assert_not_called()
            with patch.object(gala.time, "time", return_value=self.now + gala.SIMULATOR_MAX_AGE):
                gala.reap_idle_resources(self.root, self.queue)
            shutdown.assert_called_once()

    def helper(self, pid, **changes):
        process = {"pid": pid, "ppid": 1, "uid": os.getuid(), "started": self.now - gala.SIMULATOR_MAX_AGE,
                   "cpu": "0:00.01", "state": "S", "command": "/usr/bin/swift-frontend"}
        return {**process, **changes}

    def test_only_old_orphaned_helpers_with_unchanged_cpu_are_terminated(self):
        processes = [self.helper(101), self.helper(102, ppid=42), self.helper(103, started=self.now),
                     self.helper(104), self.helper(105, uid=os.getuid() + 1), self.helper(106),
                     self.helper(107, ppid=106, command="/bin/sleep")]
        gala.write_json_atomic(self.root / "reaper-state.json", {"helpers": {
            f"{p['pid']}:{p['started']}": "0:00.00" if p["pid"] == 104 else p["cpu"] for p in processes}})
        with patch.object(gala, "booted_simulators", return_value=[]), \
                patch.object(gala, "process_snapshot", side_effect=lambda pid=None: processes if pid is None else [processes[0]]), \
                patch.object(gala.os, "kill") as kill, contextlib.redirect_stdout(io.StringIO()) as log:
            gala.reap_idle_resources(self.root, self.queue)
        kill.assert_called_once_with(101, signal.SIGTERM)
        self.assertIn("terminated swift-frontend PID 101", log.getvalue())

    def test_first_observation_does_not_kill_helpers_and_reused_pid_survives(self):
        process = self.helper(101)
        with patch.object(gala, "booted_simulators", return_value=[]), \
                patch.object(gala, "process_snapshot", return_value=[process]), patch.object(gala.os, "kill") as kill:
            gala.reap_idle_resources(self.root, self.queue)
            kill.assert_not_called()
            with patch.object(gala, "process_snapshot", side_effect=[[process], [{**process, "started": self.now}]]):
                gala.reap_idle_resources(self.root, self.queue)
            kill.assert_not_called()

    def test_simulator_app_closes_only_after_last_device_shutdown(self):
        process = self.helper(101, command="/Applications/Xcode.app/Contents/Developer/Applications/Simulator.app/Contents/MacOS/Simulator")
        with patch.object(gala, "booted_simulators", side_effect=[[self.device(1, gala.SIMULATOR_MAX_AGE)], [], []]), \
                patch.object(gala.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                patch.object(gala, "process_snapshot", return_value=[process]), \
                patch.object(gala.os, "kill") as kill, contextlib.redirect_stdout(io.StringIO()):
            gala.reap_idle_resources(self.root, self.queue)
        kill.assert_called_once_with(101, signal.SIGTERM)

    def test_failed_shutdown_keeps_simulator_app_and_device_state(self):
        device = self.device(1, gala.SIMULATOR_MAX_AGE)
        with patch.object(gala, "booted_simulators", return_value=[device]), \
                patch.object(gala.subprocess, "run", return_value=SimpleNamespace(returncode=1, stderr="busy")), \
                patch.object(gala, "process_snapshot", return_value=[]), \
                patch.object(gala.os, "kill") as kill, contextlib.redirect_stdout(io.StringIO()) as log:
            gala.reap_idle_resources(self.root, self.queue)
        kill.assert_not_called()
        self.assertIn("shutdown failed: busy", log.getvalue())
        self.assertIn(device["udid"], json.loads((self.root / "reaper-state.json").read_text())["simulators"])

    def test_process_scan_parses_age_owner_and_executable_with_spaces(self):
        result = subprocess.CompletedProcess([], 0, stdout=" 42 1 501 Sun Oct  4 05:44:30 2026 0:00.01 S /Applications/My Tools/swift-frontend\n")
        with patch.object(gala.subprocess, "run", return_value=result):
            processes = gala.process_snapshot()
        self.assertEqual(processes[0]["pid"], 42)
        self.assertEqual(processes[0]["uid"], 501)
        self.assertEqual(processes[0]["command"], "/Applications/My Tools/swift-frontend")

    def test_simctl_failure_is_logged_without_stopping_housekeeping(self):
        with patch.object(gala, "booted_simulators", side_effect=subprocess.TimeoutExpired("simctl", 30)), \
                patch.object(gala, "checked", side_effect=subprocess.TimeoutExpired("simctl", 30)), \
                patch.object(gala, "simctl"), \
                contextlib.redirect_stdout(io.StringIO()) as log:
            gala.housekeeping(self.root, self.queue)
        self.assertIn("Resource cleanup failed", log.getvalue())
        self.assertIn("Simulator cleanup failed", log.getvalue())


class SimulatorTests(unittest.TestCase):
    """Simulators are disposable: jobs and idle housekeeping leave none behind with state."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.now = 1800000000
        self.queue = SimpleNamespace(lock=threading.Condition(), current=None, waiting=[])
        for mock in (patch.object(gala.sys, "platform", "darwin"), patch.object(gala.time, "time", return_value=self.now)):
            mock.start()
            self.addCleanup(mock.stop)
        self.types = SimpleNamespace(stdout=json.dumps({"devicetypes": [
            {"identifier": "type.iPhone-17-Pro", "name": "iPhone 17 Pro"},
            {"identifier": "type.iPhone-Duo", "name": "iPhone Duo"}]}))

    def device(self, index, name="iPhone 17 Pro", kind="type.iPhone-17-Pro", state="Shutdown", idle=gala.SIMULATOR_IDLE,
               runtime="iOS-27-1"):
        device = {"udid": f"00000000-0000-0000-0000-{index:012d}", "name": name, "deviceTypeIdentifier": kind,
                  "state": state, "runtime": runtime, "dataPath": str(self.root / str(index) / "data")}
        if idle is not None:
            device["lastBootedAt"] = gala.dt.datetime.fromtimestamp(self.now - idle, gala.dt.timezone.utc).isoformat()
        return device

    def runtime(self, identifier, version, platform=gala.SIMULATOR_PLATFORM, **changes):
        return {"identifier": identifier, "version": version, "platformIdentifier": platform, "state": "Ready",
                "deletable": True, "runtimeIdentifier": f"iOS-{version.replace('.', '-')}", **changes}

    def prune(self, devices):
        with patch.object(gala, "checked", return_value=self.types), \
                patch.object(gala, "simulator_devices", return_value=devices), \
                patch.object(gala, "simctl", return_value=SimpleNamespace(returncode=0, stderr="")) as simctl, \
                contextlib.redirect_stdout(io.StringIO()) as log:
            gala.prune_idle_simulators(self.root, self.queue)
        return [call.args for call in simctl.call_args_list], log.getvalue()

    def test_idle_custom_devices_are_deleted_and_used_stock_devices_erased_once(self):
        custom = self.device(1, name="Gala MB Collaboration guest 78603")
        stock, fresh = self.device(2), self.device(3, name="iPhone Duo", kind="type.iPhone-Duo", idle=None)
        recent, booted = self.device(4, name="Screenshots", idle=60), self.device(5, name="Screenshots", state="Booted")
        calls, log = self.prune([custom, stock, fresh, recent, booted])
        self.assertEqual(calls, [("delete", "unavailable"), ("delete", custom["udid"]), ("erase", stock["udid"])])
        self.assertIn("deleted custom", log)
        calls, _ = self.prune([stock, fresh])
        self.assertEqual(calls, [("delete", "unavailable")])

    def test_never_booted_custom_device_waits_for_idle_window_from_creation(self):
        device = self.device(1, name="Created by a script", idle=None)
        plist = Path(device["dataPath"]).parent / "device.plist"
        plist.parent.mkdir(parents=True)
        plist.write_text("")
        os.utime(plist, (self.now - 60, self.now - 60))
        self.assertEqual(self.prune([device])[0], [("delete", "unavailable")])
        os.utime(plist, (self.now - gala.SIMULATOR_IDLE, self.now - gala.SIMULATOR_IDLE))
        self.assertEqual(self.prune([device])[0][-1], ("delete", device["udid"]))

    def test_only_the_newest_ios_runtime_survives(self):
        runtimes = [self.runtime("old", "26.5"), self.runtime("new", "27.1"), self.runtime("older", "26.4.1"),
                    self.runtime("watch", "26.5", platform="com.apple.platform.watchsimulator"),
                    self.runtime("pinned", "26.0", deletable=False)]
        newest, stale = gala.stale_runtimes(runtimes, [])
        self.assertEqual(newest["identifier"], "new")
        self.assertEqual([image["identifier"] for image in stale], ["old", "older", "watch"])

    def test_runtime_with_a_booted_device_is_kept(self):
        booted = self.device(1, state="Booted", runtime="iOS-26-5")
        _, stale = gala.stale_runtimes([self.runtime("old", "26.5"), self.runtime("new", "27.1")], [booted])
        self.assertEqual(stale, [])

    def test_housekeeping_never_touches_runtimes(self):
        with patch.object(gala, "simulator_runtimes") as runtimes:
            self.prune([self.device(1)])
        runtimes.assert_not_called()

    def test_busy_queue_leaves_simulators_alone(self):
        self.queue.current = "running-job"
        with patch.object(gala, "prune_simulators") as prune:
            gala.prune_idle_simulators(self.root, self.queue)
        prune.assert_not_called()

    def test_job_deletes_only_simulators_it_created(self):
        before, created = self.device(1), self.device(2, name="Gala MB Collaboration owner 1", state="Booted")
        with patch.object(gala, "simulator_devices", return_value=[before, created]), \
                patch.object(gala, "simctl", return_value=SimpleNamespace(returncode=0, stderr="")) as simctl, \
                contextlib.redirect_stdout(io.StringIO()):
            gala.discard_simulators({before["udid"]})
        self.assertEqual([call.args for call in simctl.call_args_list],
                         [("shutdown", created["udid"]), ("delete", created["udid"])])

    def test_runtime_matches_patch_releases_of_the_sdk(self):
        self.assertTrue(gala.runtime_matches(self.runtime("a", "27.1.1"), "27.1"))
        self.assertTrue(gala.runtime_matches(self.runtime("a", "27.1"), "27.1"))
        self.assertFalse(gala.runtime_matches(self.runtime("a", "27.10"), "27.1"))
        self.assertFalse(gala.runtime_matches(self.runtime("a", "26.5"), "27.1"))

    def test_macos_label_prefers_newest_release_in_current_major(self):
        labels = ["macOS Tahoe 26.7.1-25G241", "macOS 27.0.1-26A434", "macOS Tahoe 26.5.2-25F99"]
        self.assertEqual(gala.macos_label(labels, "26.5.1", "26.6"), "macOS Tahoe 26.7.1-25G241")
        self.assertEqual(gala.macos_label(labels, "26.5.1", "27.0"), "macOS 27.0.1-26A434")
        self.assertIsNone(gala.macos_label(labels, "26.5.1", "28.0"))


class UpdateTests(unittest.TestCase):
    """`gala update` runs only on request and stops at steps that need the owner's password."""

    def setUp(self):
        self.options = SimpleNamespace(host="local", root="/Volumes/BlenderBuild/gala-engine")
        self.calls = []
        self.free_kb = 100 * 1024 * 1024

    def remote(self, host, *args, **kwargs):
        self.calls.append(args)
        stdout = {"id": "shlok\n", "df": f"Filesystem 1K Used Avail\n/dev/disk3s5 1 1 {self.free_kb}\n",
                  "softwareupdate": "* Label: macOS Tahoe 26.7.1-25G241\n* Label: macOS 27.0.1-26A434\n"}.get(args[0], "")
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    def update(self, runtimes=(), **status):
        status = {"macos": "26.7.1", "xcode": "27.1", "store": "27.1", "needs_macos": "26.6", "sdk": "27.1",
                  "xcode_behind": False, "macos_behind": False, "runtime_current": True, **status}
        with patch.object(gala, "validate_options"), patch.object(gala, "service_json", return_value={"jobs": []}), \
                patch.object(gala, "report_toolchain", return_value=status), \
                patch.object(gala, "remote", side_effect=self.remote), \
                patch.object(gala, "simulator_runtimes", return_value=list(runtimes)), \
                patch.object(gala, "simulator_devices", return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()) as log:
            gala.client_update(self.options)
        return log.getvalue()

    def test_busy_queue_blocks_update(self):
        with patch.object(gala, "validate_options"), \
                patch.object(gala, "service_json", return_value={"jobs": [{"job": "x"}]}), \
                patch.object(gala, "report_toolchain") as status, self.assertRaisesRegex(RuntimeError, "queue"):
            gala.client_update(self.options)
        status.assert_not_called()

    def test_old_macos_stops_with_owner_command(self):
        with self.assertRaisesRegex(RuntimeError, r"sudo softwareupdate --install 'macOS Tahoe 26.7.1-25G241' --restart --user shlok"):
            self.update(macos="26.5.1", xcode="26.5", xcode_behind=True, macos_behind=True)
        self.assertNotIn(("xcodebuild", "-downloadPlatform", "iOS"), self.calls)

    def test_old_xcode_stops_with_app_store_command(self):
        with self.assertRaisesRegex(RuntimeError, r"sudo /opt/homebrew/bin/mas upgrade 497799835"):
            self.update(xcode="26.5", xcode_behind=True)

    def test_current_xcode_downloads_runtime_and_deletes_old_ones(self):
        runtimes = [SimulatorTests.runtime(None, "old", "26.5"), SimulatorTests.runtime(None, "new", "27.1")]
        log = self.update(runtimes, runtime_current=False)
        self.assertIn(("xcodebuild", "-downloadPlatform", "iOS"), self.calls)
        self.assertIn(("xcrun", "simctl", "runtime", "delete", "old"), self.calls)
        self.assertNotIn(("xcrun", "simctl", "runtime", "delete", "new"), self.calls)
        self.assertIn("Up to date: Xcode 27.1, iOS Simulator runtime 27.1", log)

    def test_low_disk_refuses_runtime_download(self):
        self.free_kb = 10 * 1024 * 1024
        with self.assertRaisesRegex(RuntimeError, "GB free"):
            self.update(runtime_current=False)
        self.assertNotIn(("xcodebuild", "-downloadPlatform", "iOS"), self.calls)

if __name__ == "__main__":
    unittest.main()
