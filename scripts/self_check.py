#!/usr/bin/env python3
"""Repeatable behavior tests for mobile-app-orchestrator (اپ‌ساز)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("mobile_orch.py")


class MobileOrchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mobile-orch-test-")
        self.project = Path(self.temp.name)

    def tearDown(self):
        for root, _, files in os.walk(self.project):
            for fname in files:
                try:
                    (Path(root) / fname).chmod(0o666)
                except OSError:
                    pass
        self.temp.cleanup()

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=30)
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        return proc

    def test_doctor_readonly_and_packs_verified(self):
        res = self.cli("doctor")
        self.assertTrue(res["read_only"])
        self.assertGreaterEqual(res["summary"]["packs_registered"], 1)
        self.assertEqual(res["summary"]["packs_installed"], res["summary"]["packs_verified"], res["packs"])
        self.assertTrue(res["local_skills"]["android-test"]["installed"])
        self.assertTrue(res["local_skills"]["ui-ux-pro-max"]["installed"])

    def test_detect_flutter_with_fa_rtl(self):
        (self.project / "pubspec.yaml").write_text(
            "name: demo\ndependencies:\n  flutter:\n    sdk: flutter\n  flutter_localizations:\n    sdk: flutter\n  flutter_riverpod: ^3.0.0\n  firebase_core: ^3.0.0\n",
            encoding="utf-8",
        )
        (self.project / "lib" / "l10n").mkdir(parents=True)
        (self.project / "lib" / "l10n" / "app_fa.arb").write_text("{}", encoding="utf-8")
        (self.project / "android").mkdir()
        det = self.cli("detect", "--project", str(self.project))
        self.assertEqual(det["primary_stack"], "flutter")
        self.assertIn("firebase", det["backends"])
        self.assertTrue(det["rtl_signals"])
        self.assertIn("android-host", det["features"])

    def test_detect_expo(self):
        (self.project / "package.json").write_text(
            json.dumps({"dependencies": {"expo": "~55.0.0", "react-native": "0.85.0", "@supabase/supabase-js": "^2.0.0"}}),
            encoding="utf-8",
        )
        det = self.cli("detect", "--project", str(self.project))
        self.assertEqual(det["primary_stack"], "expo")
        self.assertIn("supabase", det["backends"])

    def test_detect_android_native(self):
        (self.project / "app").mkdir()
        (self.project / "app" / "build.gradle.kts").write_text(
            'plugins { id("com.android.application") }\nandroid { composeOptions {} }\n// hilt room\n',
            encoding="utf-8",
        )
        det = self.cli("detect", "--project", str(self.project))
        self.assertEqual(det["primary_stack"], "android-native")
        self.assertIn("jetpack-compose", det["features"])

    def test_flutter_route_excludes_expo_and_android_core_on_ui_phase(self):
        (self.project / "pubspec.yaml").write_text("dependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
        init = self.cli("init", "--project", str(self.project), "--name", "demo", "--goal", "build", "--rtl")
        route = init["route"]
        self.assertEqual(route["stack"], "flutter")
        self.assertTrue(route["rtl_mode"])
        ui_packs = {p["pack"] for p in route["phases"]["ui-and-motion"]["packs"]}
        self.assertIn("flutter-skills-zakaria", ui_packs)
        self.assertNotIn("expo-official", ui_packs)
        self.assertNotIn("jetpack-compose-skills", ui_packs)
        self.assertIn("persian-rtl-gate", route["phases"]["ui-and-motion"]["gates"])

    def test_gate_requires_evidence_and_handles_blocked_device(self):
        (self.project / "pubspec.yaml").write_text("dependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
        init = self.cli("init", "--project", str(self.project), "--name", "app", "--goal", "build")
        case = init["case"]
        # Cannot pass without evidence.
        self.cli("gate", "--case", case, "--phase", "discover", "--status", "passed", "--rationale", "no proof", ok=False)
        spec = self.project / "APP_SPEC.md"
        spec.write_text("# Demo Spec\n", encoding="utf-8")
        ev = self.cli("evidence", "--case", case, "--phase", "discover", "--file", str(spec), "--repro", "Initial spec")
        self.cli("gate", "--case", case, "--phase", "discover", "--status", "passed", "--evidence", ev["id"], "--rationale", "Spec locked")
        self.cli("gate", "--case", case, "--phase", "device-qa", "--status", "blocked", "--rationale", "No emulator attached")
        report = self.cli("report", "--case", case)
        self.assertEqual(report["status"], "partial")
        self.assertTrue(Path(report["report_md"]).is_file())
        self.assertIn("No emulator attached", Path(report["report_md"]).read_text(encoding="utf-8"))

    def test_tampered_evidence_invalidates_case(self):
        (self.project / "pubspec.yaml").write_text("dependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
        init = self.cli("init", "--project", str(self.project), "--name", "app", "--goal", "audit")
        case = init["case"]
        spec = self.project / "note.txt"
        spec.write_text("original\n", encoding="utf-8")
        ev = self.cli("evidence", "--case", case, "--phase", "discover", "--file", str(spec), "--repro", "note")
        snap = Path(ev["path"])
        snap.chmod(0o644)
        snap.write_text("tampered\n", encoding="utf-8")
        ver = self.cli("verify", "--case", case)
        self.assertFalse(ver["valid"])
        self.assertEqual(ver["status"], "invalidated")

    def test_no_shell_interpolation_and_reset(self):
        (self.project / "pubspec.yaml").write_text("dependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
        init = self.cli("init", "--project", str(self.project), "--name", "app", "--goal", "build")
        case = init["case"]
        marker = self.project / "should-not-exist"
        ex = self.cli(
            "exec", "--case", case, "--phase", "core-architecture", "--",
            sys.executable, "-c", "import sys; print(sys.argv[1])", f"$(touch {marker})",
        )
        self.assertFalse(marker.exists())
        self.assertEqual(ex["attempt"]["exit_code"], 0)
        res = self.cli("reset", "--case", case, "--from", "core-architecture", "--reason", "Re-run after refactor")
        self.assertIn("core-architecture", res["reset"])
        self.assertIn("release-pack", res["reset"])

    def test_catalog_search_is_readonly(self):
        res = self.cli("catalog-search", "--query", "bluetooth ble")
        self.assertFalse(res["auto_install"])
        self.assertEqual(len(res["catalogs"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
