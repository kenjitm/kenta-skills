"""Tests for install.sh, make-settings.py, statusline-wrapper.sh and claude-noche. Hermetic: each
test runs them with HOME set to a temporary folder.

    python3 -m unittest discover -s skills/decision-timeout -b
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMMIT_RULE = "Bash(git commit:*)"


class Home(unittest.TestCase):

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="dt-install-test-"))
        self.home = os.path.join(self.root, "home")
        os.makedirs(self.home)
        self.dt = os.path.join(self.home, ".claude", "decision-timeout")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env["HOME"] = self.home

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def sh(self, args, cwd=None, stdin=""):
        return subprocess.run(args, cwd=cwd or self.root, env=self.env, input=stdin,
                              capture_output=True, text=True, timeout=120)

    def install(self, *args):
        result = self.sh(["bash", os.path.join(HERE, "install.sh")] + list(args))
        self.assertEqual(0, result.returncode, result.stderr)
        return result.stdout

    def load(self, name):
        with open(os.path.join(self.dt, name)) as handle:
            return json.load(handle)

    def files(self):
        """What the tools wrote. Not ~/Library: the macOS Python keeps its bytecode cache there."""
        found = []
        for top in (".claude", ".local"):
            for folder, _, names in os.walk(os.path.join(self.home, top)):
                found.extend(os.path.relpath(os.path.join(folder, n), self.home) for n in names)
        return sorted(found)


class Install(Home):

    def test_fresh_install(self):
        out = self.install()
        for path in (".claude/decision-timeout/night-guard.py", ".claude/decision-timeout/statusline-wrapper.sh",
                     ".local/bin/claude-noche", ".claude/skills/decision-timeout/SKILL.md"):
            full = os.path.join(self.home, path)
            self.assertTrue(os.path.isfile(full), path)
            if not path.endswith(".md"):
                self.assertTrue(os.access(full, os.X_OK), path)
        self.assertTrue(os.path.isdir(os.path.join(self.dt, "projects")))
        self.assertTrue(os.path.isfile(os.path.join(self.dt, "night-deny-local.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "settings.json")))
        self.assertIn("done:", out)

    def test_settings_pair(self):
        self.install()
        plain, commits = self.load("night-settings.json"), self.load("night-settings-commits.json")
        self.assertIs(plain["disableAllHooks"], False)
        self.assertIs(commits["disableAllHooks"], False)
        self.assertIn(COMMIT_RULE, plain["permissions"]["deny"])
        self.assertNotIn(COMMIT_RULE, commits["permissions"]["deny"])
        self.assertEqual(set(plain["permissions"]["deny"]) - {COMMIT_RULE}, set(commits["permissions"]["deny"]))
        hook = lambda s: s["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertFalse(hook(plain).endswith("--commits"))
        self.assertEqual(hook(plain) + " --commits", hook(commits))
        for rule in ("Edit(~/.claude/decision-timeout/projects/**)", "Edit(//**/.claude/settings*.json)"):
            self.assertIn(rule, plain["permissions"]["deny"])

    def test_local_deny_list_reaches_both_files(self):
        self.install()
        with open(os.path.join(self.dt, "night-deny-local.txt"), "a") as handle:
            handle.write("\n# mail\nmcp__mail__send_message  \n\nmcp__chat\n")
        out = self.install()
        self.assertIn("update", out)
        for name in ("night-settings.json", "night-settings-commits.json"):
            deny = self.load(name)["permissions"]["deny"]
            self.assertIn("mcp__mail__send_message", deny)
            self.assertIn("mcp__chat", deny)
        self.assertEqual(1, len([d for d in os.listdir(self.dt) if d.startswith("backup-")]))

    def test_rerun_changes_nothing(self):
        self.install()
        before = self.files()
        out = self.install()
        self.assertNotIn("create", out)
        self.assertNotIn("update", out)
        self.assertEqual(before, self.files())

    def test_a_changed_file_is_backed_up(self):
        self.install()
        guard = os.path.join(self.dt, "night-guard.py")
        with open(guard, "a") as handle:
            handle.write("# local edit\n")
        self.install()
        backups = [d for d in os.listdir(self.dt) if d.startswith("backup-")]
        self.assertEqual(1, len(backups))
        with open(os.path.join(self.dt, backups[0], "night-guard.py")) as handle:
            self.assertTrue(handle.read().endswith("# local edit\n"))
        with open(guard) as handle, open(os.path.join(HERE, "night-guard.py")) as source:
            self.assertEqual(source.read(), handle.read())

    def test_dry_run_writes_nothing(self):
        out = self.install("--dry-run")
        self.assertIn("nothing written", out)
        self.assertEqual([], self.files())

    def test_bad_local_rule_stops_the_build(self):
        os.makedirs(self.dt)
        with open(os.path.join(self.dt, "night-deny-local.txt"), "w") as handle:
            handle.write("send every mail\n")
        result = self.sh(["bash", os.path.join(HERE, "install.sh")])
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(os.path.exists(os.path.join(self.dt, "night-settings.json")))


class StatusLine(Home):

    def settings(self, data=None):
        path = os.path.join(self.home, ".claude", "settings.json")
        if data is not None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as handle:
                json.dump(data, handle)
        with open(path) as handle:
            return json.load(handle)

    def test_wires_the_wrapper_and_keeps_the_previous_command(self):
        self.settings({"model": "x", "statusLine": {"type": "command", "command": "echo ORIG", "padding": 1}})
        self.install("--statusline")
        data = self.settings()
        self.assertEqual("x", data["model"])
        self.assertEqual(1, data["statusLine"]["padding"])
        self.assertIn("decision-timeout/statusline-wrapper.sh", data["statusLine"]["command"])
        with open(os.path.join(self.dt, "statusline-original.sh")) as handle:
            self.assertIn("echo ORIG", handle.read())
        backup = [d for d in os.listdir(self.dt) if d.startswith("backup-")]
        self.assertTrue(os.path.isfile(os.path.join(self.dt, backup[0], "settings.json")))
        self.assertIn("already routed", self.install("--statusline"))

    def test_never_wraps_the_wrapper(self):
        self.settings({"statusLine": {"type": "command",
                                      "command": "sh %s/statusline-wrapper.sh" % self.dt}})
        self.assertIn("already routed", self.install("--statusline"))
        self.assertFalse(os.path.exists(os.path.join(self.dt, "statusline-original.sh")))

    def payload(self, five, week, resets=None):
        resets = resets or int(time.time()) + 3600
        return json.dumps({"model": {"display_name": "Model"}, "rate_limits": {
            "five_hour": {"used_percentage": five, "resets_at": resets},
            "seven_day": {"used_percentage": week, "resets_at": resets + 86400}}})

    def test_wrapper_records_usage_and_prints_without_an_original(self):
        self.install()
        wrapper = os.path.join(self.dt, "statusline-wrapper.sh")
        resets = int(time.time()) + 3600
        out = self.sh(["/bin/sh", wrapper], stdin=self.payload(40, 12, resets)).stdout
        self.assertEqual("Model | 5h 40% | week 12%", out.strip())
        # a stale, lower reading for the same window does not replace the higher one
        self.sh(["/bin/sh", wrapper], stdin=self.payload(30, 10, resets))
        usage = self.load("usage.json")["rate_limits"]
        self.assertEqual(40, usage["five_hour"]["used_percentage"])
        self.assertEqual(12, usage["seven_day"]["used_percentage"])
        # a new window replaces it
        self.sh(["/bin/sh", wrapper], stdin=self.payload(5, 13, resets + 18000))
        self.assertEqual(5, self.load("usage.json")["rate_limits"]["five_hour"]["used_percentage"])

    def test_wrapper_hands_the_payload_to_the_original(self):
        self.install()
        with open(os.path.join(self.dt, "statusline-original.sh"), "w") as handle:
            handle.write("#!/bin/sh\nprintf 'ORIG:'; cat\n")
        out = self.sh(["/bin/sh", os.path.join(self.dt, "statusline-wrapper.sh")],
                      stdin=self.payload(1, 2)).stdout
        self.assertTrue(out.startswith("ORIG:{"), out)
        self.assertIn('"rate_limits"', out)


class Launcher(Home):

    def setUp(self):
        super().setUp()
        self.install_quiet()
        self.repo = os.path.join(self.root, "my-repo")
        os.makedirs(os.path.join(self.repo, "sub"))
        subprocess.run(["git", "init", "-q", self.repo], check=True, env=self.env)

    def install_quiet(self):
        self.assertEqual(0, self.sh(["bash", os.path.join(HERE, "install.sh")]).returncode)

    def noche(self, *args, cwd=None):
        return self.sh(["/bin/sh", os.path.join(self.home, ".local", "bin", "claude-noche")] + list(args),
                       cwd=cwd or os.path.join(self.repo, "sub"))

    def test_dry_run_prints_the_session_command(self):
        out = self.noche("--dry-run")
        self.assertEqual(0, out.returncode, out.stderr)
        self.assertIn("cd %s\n" % self.repo, out.stdout)
        self.assertIn('--remote-control "my-repo noche ', out.stdout)
        self.assertIn("--permission-mode bypassPermissions", out.stdout)
        self.assertIn('night-settings.json" "/decision-timeout"', out.stdout)
        commits = self.noche("--commits", "--dry-run").stdout
        self.assertIn("night-settings-commits.json", commits)
        self.assertIn('"/decision-timeout test"', self.noche("test", "--dry-run").stdout)

    def test_refuses_outside_a_repository_and_unknown_arguments(self):
        self.assertEqual(2, self.noche("--dry-run", cwd=self.root).returncode)
        self.assertEqual(2, self.noche("--bogus").returncode)


if __name__ == "__main__":
    unittest.main()
