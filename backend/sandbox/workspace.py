"""Workspace-scoped sandbox: path containment + optional argv-only command execution.

This is a policy layer. For real isolation run each session (or the whole service)
inside Docker, Firecracker, or Kata Containers — see docs/SANDBOX.md.
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from typing import Any, Iterable, Optional

_ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TERM", "HOME")


class SandboxError(Exception):
    """Tool refused or failed; message is safe to show to the model."""


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List a directory relative to the workspace root. Directories end with /.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Relative path"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file relative to the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a text file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a program as argv list (no shell) in the workspace. May be disabled or allow-listed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "argv": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Program and arguments, e.g. [\"python\", \"-m\", \"pytest\"]",
                    }
                },
                "required": ["argv"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search for files by name substring or simple content match under path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path": {"type": "string", "default": "."},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_patch",
            "description": "Replace the first occurrence of old_snippet with new_snippet in path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_snippet": {"type": "string"},
                    "new_snippet": {"type": "string"},
                },
                "required": ["path", "old_snippet", "new_snippet"],
            },
        },
    },
]


class WorkspaceSandbox:
    def __init__(
        self,
        workspace: str,
        read_roots: Iterable[str] = (),
        allow_exec: bool = False,
        allowed_executables: Optional[Iterable[str]] = None,
        command_timeout: float = 90.0,
        max_output_bytes: int = 40_000,
        max_file_bytes: int = 1_500_000,
    ):
        self.workspace = os.path.realpath(workspace)
        if not os.path.isdir(self.workspace):
            raise ValueError(f"workspace is not a directory: {workspace}")
        self.read_roots = [os.path.realpath(r) for r in read_roots]
        self.allow_exec = allow_exec
        self.allowed_executables = set(allowed_executables) if allowed_executables else None
        self.command_timeout = command_timeout
        self.max_output_bytes = max_output_bytes
        self.max_file_bytes = max_file_bytes

    def _resolve(self, path: Any, write: bool) -> str:
        if not isinstance(path, str) or not path or "\x00" in path:
            raise SandboxError("path must be a non-empty string")
        # Join relative to workspace then realpath (follows symlinks)
        real = os.path.realpath(os.path.join(self.workspace, path))
        roots = [self.workspace] if write else [self.workspace, *self.read_roots]
        if not any(_inside(real, r) for r in roots):
            raise SandboxError("path is outside the permitted roots")
        return real

    def tool_list_dir(self, path: str = ".") -> str:
        p = self._resolve(path, write=False)
        if not os.path.isdir(p):
            raise SandboxError("not a directory")
        names = sorted(
            n + ("/" if os.path.isdir(os.path.join(p, n)) else "")
            for n in os.listdir(p)
        )
        return "\n".join(names[:800]) + ("\n[truncated]" if len(names) > 800 else "")

    def tool_read_file(self, path: str) -> str:
        p = self._resolve(path, write=False)
        if not os.path.isfile(p):
            raise SandboxError("not a regular file")
        with open(p, "rb") as f:
            data = f.read(self.max_file_bytes + 1)
        note = "\n[truncated]" if len(data) > self.max_file_bytes else ""
        return data[: self.max_file_bytes].decode("utf-8", errors="replace") + note

    def tool_write_file(self, path: str, content: str) -> str:
        if not isinstance(content, str):
            raise SandboxError("content must be a string")
        data = content.encode("utf-8")
        if len(data) > self.max_file_bytes:
            raise SandboxError("content exceeds max_file_bytes")
        p = self._resolve(path, write=True)
        if os.path.isdir(p):
            raise SandboxError("target is a directory")
        os.makedirs(os.path.dirname(p) or self.workspace, exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return f"wrote {len(data)} bytes to {os.path.relpath(p, self.workspace)}"

    def tool_run_command(self, argv: list) -> str:
        if not self.allow_exec:
            raise SandboxError("command execution is disabled")
        if not (
            isinstance(argv, list)
            and argv
            and len(argv) <= 64
            and all(isinstance(a, str) for a in argv)
        ):
            raise SandboxError("argv must be a non-empty list of strings (max 64)")
        if self.allowed_executables is not None:
            base = os.path.basename(argv[0])
            if base not in self.allowed_executables:
                raise SandboxError(f"executable '{base}' is not allowed")
        env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
        env["HOME"] = self.workspace
        env["PWD"] = self.workspace
        try:
            proc = subprocess.Popen(
                argv,
                cwd=self.workspace,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as e:
            raise SandboxError(f"cannot start command: {type(e).__name__}") from None
        timed_out = False
        try:
            out, _ = proc.communicate(timeout=self.command_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            out, _ = proc.communicate()
        text = out[: self.max_output_bytes].decode("utf-8", errors="replace")
        if len(out) > self.max_output_bytes:
            text += "\n[output truncated]"
        head = (
            f"TIMEOUT after {self.command_timeout}s (killed)"
            if timed_out
            else f"exit_code={proc.returncode}"
        )
        return f"{head}\n{text}"

    def tool_search_files(self, pattern: str, path: str = ".") -> str:
        if not isinstance(pattern, str) or not pattern:
            raise SandboxError("pattern required")
        root = self._resolve(path, write=False)
        hits: list[str] = []
        pat = pattern.lower()
        for dirpath, dirnames, filenames in os.walk(root):
            # skip common noise
            dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", "__pycache__", ".venv", "venv"}]
            for name in filenames:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, self.workspace)
                if pat in name.lower():
                    hits.append(rel)
                    continue
                try:
                    if os.path.getsize(full) > 200_000:
                        continue
                    with open(full, "rb") as f:
                        chunk = f.read(50_000)
                    if pat.encode() in chunk.lower():
                        hits.append(rel)
                except OSError:
                    pass
            if len(hits) >= 80:
                break
        if not hits:
            return "(no matches)"
        return "\n".join(hits[:80]) + ("\n[truncated]" if len(hits) >= 80 else "")

    def tool_apply_patch(self, path: str, old_snippet: str, new_snippet: str) -> str:
        if not isinstance(old_snippet, str) or not isinstance(new_snippet, str):
            raise SandboxError("snippets must be strings")
        p = self._resolve(path, write=True)
        if not os.path.isfile(p):
            raise SandboxError("not a regular file")
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        if old_snippet not in text:
            raise SandboxError("old_snippet not found in file")
        text = text.replace(old_snippet, new_snippet, 1)
        data = text.encode("utf-8")
        if len(data) > self.max_file_bytes:
            raise SandboxError("result exceeds max_file_bytes")
        with open(p, "wb") as f:
            f.write(data)
        return f"patched {os.path.relpath(p, self.workspace)}"

    def execute(self, name: str, args: dict) -> tuple[bool, str]:
        """Dispatch one tool call. Never raises for model mistakes. Returns (ok, text)."""
        fn = {
            "list_dir": self.tool_list_dir,
            "read_file": self.tool_read_file,
            "write_file": self.tool_write_file,
            "run_command": self.tool_run_command,
            "search_files": self.tool_search_files,
            "apply_patch": self.tool_apply_patch,
        }.get(name)
        if fn is None:
            return False, f"ERROR: unknown tool '{name}'"
        try:
            return True, fn(**args)
        except SandboxError as e:
            return False, f"ERROR: {e}"
        except TypeError:
            return False, "ERROR: bad or missing arguments"
        except Exception as e:  # pragma: no cover
            return False, f"ERROR: unexpected {type(e).__name__}"
