#!/usr/bin/env python3
"""Start a temporary engine and Vite; terminate both process trees on exit."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def stop(process: subprocess.Popen) -> None:
    if os.name == "nt":
        # The venv launcher and PyInstaller bootloader each have a second child.
        # Wait on every captured process handle before deleting temporary DBs.
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                        ("name", wintypes.WCHAR * 260)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
        if snapshot == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_last_error(), "Cannot inspect development process tree")
        parents = {}
        try:
            entry = Entry(); entry.dwSize = ctypes.sizeof(Entry)
            exists = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while exists:
                parents[entry.pid] = entry.parent
                exists = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel.CloseHandle(snapshot)
        tree = {process.pid}
        while True:
            children = {pid for pid, parent in parents.items() if parent in tree}
            if children <= tree:
                break
            tree |= children
        handles = {pid: kernel.OpenProcess(0x100000, False, pid) for pid in tree}
        try:
            result = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, text=True, check=False)
            for pid, handle in handles.items():
                if not handle:
                    continue  # Process already exited before its handle was opened.
                if kernel.WaitForSingleObject(handle, 5000) == 258:
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=True)
                    if kernel.WaitForSingleObject(handle, 5000) != 0:
                        raise RuntimeError(f"Process {pid} did not exit after tree cleanup")
            if result.returncode != 0 and process.poll() is None:
                raise RuntimeError(f"Cannot terminate development process tree: {result.stderr.strip()}")
            process.wait(timeout=5)
        finally:
            for handle in handles.values():
                if handle:
                    kernel.CloseHandle(handle)
    else:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
            except ProcessLookupError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--web-port", type=int, default=5173)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".open-kiln")
    args = parser.parse_args()
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        parser.error("Create .venv and install packages/engine first. See README.md.")
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        parser.error("pnpm is required; run pnpm install before development.")
    for port in (args.port, args.web_port):
        with socket.socket() as listener:
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                parser.error(f"127.0.0.1:{port} is already in use; choose another port or stop the existing server.")
    output = ROOT / "build" / "dev"
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OPEN_KILN_API_URL=f"http://127.0.0.1:{args.port}", OPEN_KILN_WEB_DIR="")
    # Windows helpers remain hidden. POSIX helpers have a process group for cleanup.
    process_options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    children: list[subprocess.Popen] = []
    try:
        with (output / "engine.log").open("w", encoding="utf-8") as engine_log, (output / "web.log").open("w", encoding="utf-8") as web_log:
            engine = subprocess.Popen([str(python), "-m", "open_kiln", "--host", "127.0.0.1", "--port", str(args.port), "--data-dir", str(args.data_dir.resolve())], cwd=ROOT, env=env, stdout=engine_log, stderr=subprocess.STDOUT, **process_options)
            children.append(engine)
            for _ in range(120):
                if engine.poll() is not None:
                    raise RuntimeError(f"Engine exited with code {engine.returncode}; inspect {output / 'engine.log'}")
                try:
                    headers = {"Authorization": f"Bearer {env['OPEN_KILN_TOKEN']}"} if env.get("OPEN_KILN_TOKEN") else {}
                    with urlopen(Request(f"http://127.0.0.1:{args.port}/api/v1/health", headers=headers), timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.25)
            else:
                raise RuntimeError(f"Engine did not become ready; inspect {output / 'engine.log'}")
            web = subprocess.Popen([pnpm, "--filter", "@open-kiln/web", "dev", "--host", "127.0.0.1", "--port", str(args.web_port)], cwd=ROOT, env=env, stdout=web_log, stderr=subprocess.STDOUT, **process_options)
            children.append(web)
            print(f"Open http://127.0.0.1:{args.web_port} — engine http://127.0.0.1:{args.port}", flush=True)
            print(f"Temporary processes; Ctrl+C stops both. Logs: {output}", flush=True)
            while all(process.poll() is None for process in children):
                time.sleep(0.5)
            raise RuntimeError(f"A development process exited; inspect logs in {output}")
    finally:
        for process in reversed(children):
            stop(process)


if __name__ == "__main__":
    def interrupt(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, interrupt)
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped development processes.")
    except (OSError, RuntimeError) as error:
        print(f"Development startup failed: {error}", file=sys.stderr)
        raise SystemExit(1)
