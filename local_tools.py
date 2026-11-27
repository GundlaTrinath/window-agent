"""Local tools. Every operation requires a fresh, explicit human decision."""

import base64
import difflib
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from windows_job import ProcessJob


LOCAL_TOOL_NAMES = {"list_directory", "read_file", "write_file", "run_terminal", "ask_user"}
MAX_FILE_BYTES = 64 * 1024
MAX_OUTPUT_BYTES = 32 * 1024
TERMINAL_TIMEOUT = 60


class ToolError(Exception):
    pass


class LocalTools:
    def __init__(self, base_directory, review, cancel, check_cancel, secrets=()):
        # This is a fallback for relative paths, not a boundary. Each operation
        # names its actual target in a separate human review.
        self.base_directory = Path(base_directory).resolve(strict=True)
        self.review = review
        self.cancel = cancel
        self.check_cancel = check_cancel
        self.secrets = tuple(value for value in secrets if value)

    def clean(self, text):
        for secret in self.secrets:
            text = text.replace(secret, "[redacted]")
        return text

    def path(self, value):
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise ToolError("Provide a local file or folder path.")
        raw = Path(value).expanduser()
        if str(raw).startswith("\\\\"):
            raise ToolError("Use a local drive path; network and device paths are not supported.")
        # Reject alternate data streams as well as sensitive metadata paths.
        if any(":" in part for part in raw.parts[1:]) or (not raw.is_absolute() and ":" in value):
            raise ToolError("Alternate data streams are not supported.")
        candidate = self.base_directory / raw
        resolved = candidate.resolve()
        if str(resolved).startswith("\\\\"):
            raise ToolError("Use a local drive path; network and device paths are not supported.")
        for part in (*candidate.parts, *resolved.parts):
            name = part.lower().rstrip(" .")
            if name in {".git", ".venv", ".ssh", ".aws", ".codex", ".agents"} or name == ".env" or name.startswith(".env."):
                raise ToolError("Environment secrets and private metadata are excluded from file tools.")
        return resolved

    def approve(self, title, detail, question=False):
        self.check_cancel()
        if self.review is None:
            return None
        decision = self.review({"title": title, "detail": self.clean(detail), "question": question})
        self.check_cancel()
        return decision

    @staticmethod
    def read_bytes(path):
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ToolError("File exceeds the 64 KB text-file limit.")
        if b"\x00" in data:
            raise ToolError("Binary files are not supported.")
        data.decode("utf-8-sig")
        return data

    def execute(self, name, arguments):
        self.check_cancel()
        try:
            if not isinstance(arguments, dict):
                raise ToolError("Tool arguments must be an object.")
            return self._execute(name, arguments)
        except (ToolError, UnicodeError) as error:
            return {"error": self.clean(str(error)) if isinstance(error, ToolError) else "Use a UTF-8 text file."}
        except OSError:
            return {"error": "Could not access the requested file, folder, or terminal. Check the path and permissions."}

    def _execute(self, name, args):
        reason = args.get("reason", "")
        if not isinstance(reason, str) or len(reason) > 2000:
            raise ToolError("Use a short reason for this action.")
        if name == "ask_user":
            question = args.get("question")
            if not isinstance(question, str) or not question.strip() or len(question) > 4000:
                raise ToolError("Ask one clear question under 4,000 characters.")
            answer = self.approve("Your input is needed", question, question=True)
            if not isinstance(answer, str) or not answer.strip():
                return {"denied": True}
            return {"answer": self.clean(answer.strip())}
        if name == "run_terminal":
            return self.terminal(args, reason)
        if name not in {"list_directory", "read_file", "write_file"}:
            raise ToolError("Unknown local tool.")
        path = self.path(args.get("path", "."))
        if name in {"list_directory", "read_file"}:
            label = "List folder" if name == "list_directory" else "Read file"
            if self.approve(label, f"{reason}\n\n{path}\n\nThe result will be sent to Gemini.") is not True:
                return {"denied": True}
            # Resolve again after the human's decision; a link may have changed.
            if self.path(args.get("path", ".")) != path:
                raise ToolError("The path changed during review. Request a new review.")
            if name == "list_directory":
                entries = []
                truncated = False
                for child in path.iterdir():
                    try:
                        safe = self.path(str(child))
                    except ToolError:
                        continue
                    if len(entries) >= 200:
                        truncated = True
                        break
                    entries.append({"name": self.clean(child.name), "directory": safe.is_dir()})
                return {"path": str(path), "entries": entries, "truncated": truncated}
            return {"path": str(path), "text": self.clean(self.read_bytes(path).decode("utf-8-sig"))}

        text = args.get("content")
        if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_FILE_BYTES:
            raise ToolError("Provide the complete new UTF-8 content, at most 64 KB.")
        if not path.parent.is_dir():
            raise ToolError("Parent folder does not exist. Create it with a reviewed terminal command first.")
        before = self.read_bytes(path) if path.exists() else None
        after = text.encode("utf-8")
        if before == after:
            return {"path": str(path), "result": "Already matches; no changes made."}
        old_text = before.decode("utf-8-sig") if before is not None else ""
        diff = "\n".join(difflib.unified_diff(old_text.splitlines(), text.splitlines(),
                                             fromfile=str(path), tofile=str(path), lineterm=""))
        detail = f"{reason}\n\nFile: {path}\nAction: {'Create' if before is None else 'Replace'}\n\n{diff}\n\n--- Complete new content (UTF-8) ---\n{text}"
        if self.approve("Review file change", detail) is not True:
            return {"denied": True}
        if self.path(args["path"]) != path or (self.read_bytes(path) if path.exists() else None) != before:
            raise ToolError("File changed during review. Read it again and request a new review.")
        self.check_cancel()
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".agent-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(after)
            self.check_cancel()
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return {"path": str(path), "result": "File saved", "bytes": len(after)}

    def terminal(self, args, reason):
        command = args.get("command")
        if not isinstance(command, str) or not command.strip() or len(command) > 12000:
            raise ToolError("Provide a PowerShell command under 12,000 characters.")
        if "cwd" not in args:
            raise ToolError("Choose the relevant existing working folder and provide it as cwd.")
        cwd = self.path(args["cwd"])
        if not cwd.is_dir():
            raise ToolError("Terminal working folder does not exist.")
        detail = (f"{reason}\n\nPowerShell in: {cwd}\nTimeout: 60 seconds\n\n{command}\n\n"
                  "This command runs with your Windows account permissions, not in a sandbox. "
                  "It can access files outside this folder and the network. "
                  "Output will be sent to Gemini. Allow only if you understand the command.")
        if self.approve("Run terminal command?", detail) is not True:
            return {"denied": True}
        if self.path(args["cwd"]) != cwd:
            raise ToolError("Working folder changed during review. Request a new review.")
        self.check_cancel()
        script = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new();\n"
                  "$ProgressPreference = 'SilentlyContinue';\n" + command)
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        environment = {key: value for key, value in os.environ.items()
                       if not any(word in key.upper() for word in ("API_KEY", "TOKEN", "SECRET", "PASSWORD"))}
        job = ProcessJob()
        process = None
        try:
            process = subprocess.Popen(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand", encoded],
                cwd=cwd, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            job.assign(process.pid)
        except BaseException:
            job.close()
            if process is not None:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
                process.stdout.close()
            raise
        output = bytearray()
        truncated = threading.Event()

        def drain():
            try:
                while chunk := process.stdout.read(4096):
                    available = MAX_OUTPUT_BYTES - len(output)
                    output.extend(chunk[:available])
                    if len(chunk) > available:
                        truncated.set()
            except (OSError, ValueError):
                pass

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        timed_out = False
        deadline = time.monotonic() + TERMINAL_TIMEOUT
        try:
            while process.poll() is None:
                self.check_cancel()
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                self.cancel.wait(.05)
        finally:
            # Also closes descendants that outlive the shell itself.
            job.close()
            if process.poll() is None:
                process.wait(timeout=5)
            reader.join(timeout=2)
            if not reader.is_alive():
                process.stdout.close()
        self.check_cancel()
        return {"exit_code": process.returncode, "output": self.clean(bytes(output).decode("utf-8", errors="replace")),
                "truncated": truncated.is_set() or reader.is_alive(), "timed_out": timed_out}
