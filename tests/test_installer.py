import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STOP_CHECK = REPO_ROOT / "plugin" / "autonomous-perfection" / "scripts" / "stop-check.py"
PATCH_PICOM = REPO_ROOT / "scripts" / "patch-picom.py"
INSTALL_SH = REPO_ROOT / "install.sh"

LEGACY_PICOM_SAMPLE = """\
shadow-exclude = [ "name = 'Notification'", "class_g = 'Rofi'", "class_g = 'VarwinClient'" ];
blur-background-exclude = [ "window_type = 'desktop'", "class_g = 'VarwinClient'", "class_g = 'Varwin18'" ];
rounded-corners-exclude = [ "window_type = 'dock'" ];
focus-exclude = [ "window_type = 'dock'", "class_g = 'Rofi'", "class_g = 'VarwinClient'" ];
unredir-if-possible-exclude = [ "class_g = 'firefox'" ];
opacity-rule = [
  "90:class_g = 'Thunar'",
  "80:class_g = 'vxwm'",   /* bar comment */
  "100:class_g = 'VarwinClient'",
  "100:class_g = 'Varwin18'"
];
"""

MODERN_PICOM_SAMPLE = """\
backend = "glx";
rules = (
  { match = "window_type = 'tooltip'"; fade = true; shadow = true; opacity = 0.75; },
  { match = "focused"; opacity = 1.0; },
);
"""

MINIMAL_PICOM_SAMPLE = """\
backend = "glx";
vsync = true;
"""


class StopCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-stop-check-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.state_file = self.tmp / "state.json"
        self.transcript = self.tmp / "transcript.jsonl"
        self._git("init")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test User")
        (self.repo / "README.md").write_text("# Test\n", encoding="utf-8")
        self._git("add", "README.md")
        self._git("commit", "-m", "chore: initial commit")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True)

    def _write_transcript(self, entries):
        self.transcript.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

    def _run_hook(self, termination_reason="NO_TOOL_CALL"):
        env = os.environ.copy()
        env["AGY_STOP_STATE_FILE"] = str(self.state_file)
        payload = {
            "conversationId": "conv-unit",
            "cwd": str(self.repo),
            "transcriptPath": str(self.transcript),
            "terminationReason": termination_reason,
            "fullyIdle": True,
        }
        proc = subprocess.run(
            ["python3", str(STOP_CHECK)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        self.assertEqual(proc.stderr, "")
        return json.loads(proc.stdout)

    def test_all_seven_cases(self):
        # Case 1: Pure Q&A
        self._write_transcript([
            {"step_index": 0, "type": "USER_INPUT", "content": "info"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": "README.md"}}]},
        ])
        self.assertEqual(self._run_hook()["decision"], "allow")

        # Case 2: Dirty git repo -> Gate 1
        (self.repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
        self._write_transcript([
            {"step_index": 2, "type": "USER_INPUT", "content": "add app"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "write_file", "args": {"Path": "app.py"}}]},
        ])
        res2 = self._run_hook()
        self.assertEqual(res2["decision"], "continue")
        self.assertIn("Gate 1/5", res2["reason"])

        # Case 7: USER_CANCELED even while dirty
        self.assertEqual(self._run_hook(termination_reason="USER_CANCELED")["decision"], "allow")

        # Case 3: Committed failing scripts/verify.sh -> Gate 2
        scripts_dir = self.repo / "scripts"
        scripts_dir.mkdir()
        verify_sh = scripts_dir / "verify.sh"
        verify_sh.write_text("#!/bin/sh\necho 'boom detail'\nexit 1\n", encoding="utf-8")
        verify_sh.chmod(0o755)
        self._git("add", "app.py", "scripts/verify.sh")
        self._git("commit", "-m", "test: failing verify")
        self._write_transcript([
            {"step_index": 4, "type": "USER_INPUT", "content": "commit failing"},
            {"step_index": 5, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git commit -m 'x'"}}]},
        ])
        res3 = self._run_hook()
        self.assertEqual(res3["decision"], "continue")
        self.assertIn("Gate 2/5", res3["reason"])
        self.assertIn("boom detail", res3["reason"])

        # Case 4: Passing verify.sh, missing WORKLOG.md -> Gate 3
        verify_sh.write_text("#!/bin/sh\necho 'ok'\nexit 0\n", encoding="utf-8")
        self._git("add", "scripts/verify.sh")
        self._git("commit", "-m", "fix: pass verify")
        self._write_transcript([
            {"step_index": 6, "type": "USER_INPUT", "content": "fix verify"},
            {"step_index": 7, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git commit -m 'fix'"}}]},
        ])
        res4 = self._run_hook()
        self.assertEqual(res4["decision"], "continue")
        self.assertIn("Gate 3/5", res4["reason"])

        # Case 5: WORKLOG.md present + unchecked ROADMAP.md -> Gate 4
        (self.repo / "WORKLOG.md").write_text("# Log\n", encoding="utf-8")
        (self.repo / "ROADMAP.md").write_text("- [x] done\n- [ ] optional scaling task\n", encoding="utf-8")
        self._git("add", "WORKLOG.md", "ROADMAP.md")
        self._git("commit", "-m", "docs: add log and roadmap")
        self._write_transcript([
            {"step_index": 8, "type": "USER_INPUT", "content": "log"},
            {"step_index": 9, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"name": "write_file", "args": {"Path": "WORKLOG.md"}},
                {"name": "run_command", "args": {"CommandLine": "git commit -m 'docs'"}},
            ]},
        ])
        res5 = self._run_hook()
        self.assertEqual(res5["decision"], "continue")
        self.assertIn("Gate 4/5", res5["reason"])
        self.assertIn("optional scaling task", res5["reason"])

        # Case 6: All checked -> Gate 5 once, then allow
        (self.repo / "ROADMAP.md").write_text("- [x] done\n- [x] optional scaling task\n", encoding="utf-8")
        (self.repo / "WORKLOG.md").write_text("# Log\n- Completed.\n", encoding="utf-8")
        self._git("add", "ROADMAP.md", "WORKLOG.md")
        self._git("commit", "-m", "chore: finish roadmap")
        self._write_transcript([
            {"step_index": 10, "type": "USER_INPUT", "content": "finish"},
            {"step_index": 11, "type": "PLANNER_RESPONSE", "tool_calls": [
                {"name": "edit_file", "args": {"Path": "WORKLOG.md"}},
                {"name": "run_command", "args": {"CommandLine": "git commit -m 'chore'"}},
            ]},
        ])
        res6a = self._run_hook()
        self.assertEqual(res6a["decision"], "continue")
        self.assertIn("Gate 5/5", res6a["reason"])
        self.assertEqual(self._run_hook()["decision"], "allow")


class PatchPicomTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-patch-picom-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args):
        return subprocess.run(
            ["python3", str(PATCH_PICOM), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_legacy_patch_idempotency_and_revert(self):
        cfg = self.tmp / "picom.conf"
        cfg.write_text(LEGACY_PICOM_SAMPLE, encoding="utf-8")

        self.assertEqual(self._run("--check", str(cfg)).returncode, 1)
        self.assertEqual(self._run(str(cfg)).returncode, 0)
        self.assertTrue((self.tmp / "picom.conf.bak").is_file())

        patched = cfg.read_text(encoding="utf-8")
        self.assertIn("shadow-exclude = [ \"name = 'Notification'\", \"class_g = 'Rofi'\", \"class_g = 'VarwinClient'\", \"class_g = 'open-skydive'\" ];", patched)
        self.assertIn("blur-background-exclude = [ \"window_type = 'desktop'\", \"class_g = 'VarwinClient'\", \"class_g = 'Varwin18'\", \"class_g = 'open-skydive'\" ];", patched)
        self.assertIn("rounded-corners-exclude = [ \"window_type = 'dock'\", \"class_g = 'open-skydive'\" ];", patched)
        self.assertIn("focus-exclude = [ \"window_type = 'dock'\", \"class_g = 'Rofi'\", \"class_g = 'VarwinClient'\", \"class_g = 'open-skydive'\" ];", patched)
        self.assertIn("unredir-if-possible-exclude = [ \"class_g = 'firefox'\", \"class_g = 'open-skydive'\" ];", patched)
        self.assertIn("\"100:class_g = 'Varwin18'\",\n  \"100:class_g = 'open-skydive'\"\n];", patched)

        # Idempotency
        self.assertEqual(self._run("--check", str(cfg)).returncode, 0)
        res_second = self._run(str(cfg))
        self.assertEqual(res_second.returncode, 0)
        self.assertIn("[unchanged]", res_second.stdout)
        self.assertEqual(cfg.read_text(encoding="utf-8"), patched)

        # Revert restores original content while keeping other entries
        self.assertEqual(self._run("--revert", str(cfg)).returncode, 0)
        reverted = cfg.read_text(encoding="utf-8")
        self.assertNotIn("open-skydive", reverted)
        self.assertIn("VarwinClient", reverted)
        self.assertIn("Varwin18", reverted)
        self.assertIn("/* bar comment */", reverted)
        self.assertEqual(reverted, LEGACY_PICOM_SAMPLE)

    def test_modern_rules_syntax(self):
        cfg = self.tmp / "modern.conf"
        cfg.write_text(MODERN_PICOM_SAMPLE, encoding="utf-8")

        self.assertEqual(self._run("--check", str(cfg)).returncode, 1)
        self.assertEqual(self._run(str(cfg)).returncode, 0)
        patched = cfg.read_text(encoding="utf-8")
        self.assertIn("match = \"class_g = 'open-skydive'\"", patched)
        self.assertIn("blur-background = false;", patched)
        self.assertEqual(self._run("--check", str(cfg)).returncode, 0)

        self.assertEqual(self._run("--revert", str(cfg)).returncode, 0)
        reverted = cfg.read_text(encoding="utf-8")
        self.assertNotIn("open-skydive", reverted)
        self.assertIn("tooltip", reverted)
        self.assertIn("focused", reverted)

    def test_minimal_fallback_block(self):
        cfg = self.tmp / "minimal.conf"
        cfg.write_text(MINIMAL_PICOM_SAMPLE, encoding="utf-8")

        self.assertEqual(self._run("--check", str(cfg)).returncode, 1)
        self.assertEqual(self._run(str(cfg)).returncode, 0)
        patched = cfg.read_text(encoding="utf-8")
        self.assertIn("# BEGIN open-skydive", patched)
        self.assertIn("# END open-skydive", patched)
        self.assertEqual(self._run("--check", str(cfg)).returncode, 0)

        self.assertEqual(self._run("--revert", str(cfg)).returncode, 0)
        reverted = cfg.read_text(encoding="utf-8")
        self.assertNotIn("open-skydive", reverted)
        self.assertEqual(reverted, MINIMAL_PICOM_SAMPLE)


class InstallerEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-install-sh-"))
        self.fake_home = self.tmp / "home"
        self.fake_home.mkdir()
        self.skydive = self.fake_home / "open-skydive"
        (self.skydive / "desktop").mkdir(parents=True)
        (self.skydive / "desktop" / "mcp.mjs").write_text("#!/usr/bin/env node\nconsole.log('{}')\n", encoding="utf-8")
        (self.skydive / "assets").mkdir(parents=True)
        (self.skydive / "assets" / "icon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n", encoding="utf-8")
        (self.skydive / "assets" / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        picom_dir = self.fake_home / ".config" / "picom"
        picom_dir.mkdir(parents=True)
        self.picom_conf = picom_dir / "picom.conf"
        self.picom_conf.write_text(LEGACY_PICOM_SAMPLE, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_install(self, *args):
        env = os.environ.copy()
        env["HOME"] = str(self.fake_home)
        return subprocess.run(
            ["bash", str(INSTALL_SH), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_dry_run_install_verify_uninstall(self):
        # 1. --dry-run makes zero changes
        dry = self._run_install("--dry-run", "--skip-pacman", "--skip-desktop", "--skydive-dir", str(self.skydive))
        self.assertEqual(dry.returncode, 0, dry.stderr)
        plugin_dir = self.fake_home / ".gemini" / "config" / "plugins" / "autonomous-perfection"
        desktop_path = self.fake_home / ".local" / "share" / "applications" / "open-skydive.desktop"
        icon_svg_path = self.fake_home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "open-skydive.svg"
        icon_png_path = self.fake_home / ".local" / "share" / "icons" / "hicolor" / "512x512" / "apps" / "open-skydive.png"
        self.assertFalse(plugin_dir.exists())
        self.assertFalse(desktop_path.exists())
        self.assertFalse(icon_svg_path.exists())
        self.assertFalse(icon_png_path.exists())
        self.assertEqual(self.picom_conf.read_text(encoding="utf-8"), LEGACY_PICOM_SAMPLE)

        # 2. Full install in isolated HOME
        inst = self._run_install("--skip-pacman", "--skip-desktop", "--skydive-dir", str(self.skydive))
        self.assertEqual(inst.returncode, 0, inst.stderr + inst.stdout)

        mcp_cfg_path = plugin_dir / "mcp_config.json"
        agents_path = plugin_dir / "rules" / "AGENTS.md"
        stop_check_path = plugin_dir / "scripts" / "stop-check.py"
        launcher_path = self.fake_home / ".local" / "bin" / "open-skydive-desktop"

        self.assertTrue(mcp_cfg_path.is_file())
        self.assertTrue(agents_path.is_file())
        self.assertTrue(stop_check_path.is_file())
        self.assertTrue(os.access(stop_check_path, os.X_OK))
        self.assertTrue(launcher_path.is_file())
        self.assertTrue(os.access(launcher_path, os.X_OK))
        self.assertTrue(desktop_path.is_file())
        self.assertTrue(icon_svg_path.is_file())
        self.assertTrue(icon_png_path.is_file())

        mcp_data = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
        server = mcp_data["mcpServers"]["open-skydive"]
        self.assertEqual(server["args"], [f"{self.skydive}/desktop/mcp.mjs"])
        self.assertEqual(server["env"]["SKYDIVE_OCR_LANG"], "eng+rus")
        self.assertNotIn("__", mcp_cfg_path.read_text(encoding="utf-8"))
        self.assertIn(str(self.skydive), agents_path.read_text(encoding="utf-8"))
        self.assertNotIn("__SKYDIVE_DIR__", agents_path.read_text(encoding="utf-8"))
        self.assertIn(str(self.skydive), launcher_path.read_text(encoding="utf-8"))
        desktop_text = desktop_path.read_text(encoding="utf-8")
        self.assertIn(f"Exec={launcher_path}", desktop_text)
        self.assertIn("Icon=open-skydive", desktop_text)
        self.assertIn("StartupWMClass=open-skydive", desktop_text)
        self.assertNotIn("__", desktop_text)
        self.assertIn("open-skydive", self.picom_conf.read_text(encoding="utf-8"))
        self.assertTrue((self.picom_conf.with_name("picom.conf.bak")).is_file())

        # 3. --verify passes
        ver = self._run_install("--verify", "--skydive-dir", str(self.skydive))
        self.assertEqual(ver.returncode, 0, ver.stderr + ver.stdout)

        # 4. --uninstall cleans up plugin, launcher, desktop entry, icons, and reverts picom.conf
        un = self._run_install("--uninstall", "--skydive-dir", str(self.skydive))
        self.assertEqual(un.returncode, 0, un.stderr + un.stdout)
        self.assertFalse(plugin_dir.exists())
        self.assertFalse(launcher_path.exists())
        self.assertFalse(desktop_path.exists())
        self.assertFalse(icon_svg_path.exists())
        self.assertFalse(icon_png_path.exists())
        self.assertEqual(self.picom_conf.read_text(encoding="utf-8"), LEGACY_PICOM_SAMPLE)


if __name__ == "__main__":
    unittest.main()
