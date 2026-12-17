"""Sandbox unit tests (no network)."""
import os
import tempfile
import unittest

from backend.sandbox.workspace import WorkspaceSandbox, SandboxError


class SandboxTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._t.name)
        self.ws = os.path.join(self.tmp, "ws")
        os.makedirs(self.ws)

    def tearDown(self):
        self._t.cleanup()

    def test_write_and_read(self):
        s = WorkspaceSandbox(self.ws)
        ok, out = s.execute("write_file", {"path": "a.txt", "content": "hello"})
        self.assertTrue(ok)
        ok, out = s.execute("read_file", {"path": "a.txt"})
        self.assertTrue(ok)
        self.assertEqual(out, "hello")

    def test_path_escape_blocked(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        open(os.path.join(outside, "secret.txt"), "w").write("SECRET")
        s = WorkspaceSandbox(self.ws)
        ok, out = s.execute("read_file", {"path": "../outside/secret.txt"})
        self.assertFalse(ok)
        self.assertTrue(out.startswith("ERROR"))
        ok, out = s.execute("write_file", {"path": "../outside/x.txt", "content": "no"})
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(os.path.join(outside, "x.txt")))

    def test_exec_disabled(self):
        s = WorkspaceSandbox(self.ws)
        ok, out = s.execute("run_command", {"argv": ["echo", "hi"]})
        self.assertFalse(ok)
        self.assertIn("disabled", out)

    def test_exec_allowlist(self):
        s = WorkspaceSandbox(self.ws, allow_exec=True, allowed_executables=["echo"])
        ok, out = s.execute("run_command", {"argv": ["echo", "ok"]})
        self.assertTrue(ok)
        self.assertIn("ok", out)
        ok, out = s.execute("run_command", {"argv": ["ls"]})
        self.assertFalse(ok)

    def test_list_dir(self):
        open(os.path.join(self.ws, "f.py"), "w").write("x")
        os.makedirs(os.path.join(self.ws, "sub"))
        s = WorkspaceSandbox(self.ws)
        ok, out = s.execute("list_dir", {"path": "."})
        self.assertTrue(ok)
        self.assertIn("f.py", out)
        self.assertIn("sub/", out)

    def test_apply_patch(self):
        open(os.path.join(self.ws, "m.py"), "w").write("def a():\n    return 1\n")
        s = WorkspaceSandbox(self.ws)
        ok, out = s.execute("apply_patch", {
            "path": "m.py",
            "old_snippet": "return 1",
            "new_snippet": "return 2",
        })
        self.assertTrue(ok)
        ok, out = s.execute("read_file", {"path": "m.py"})
        self.assertIn("return 2", out)


if __name__ == "__main__":
    unittest.main()
