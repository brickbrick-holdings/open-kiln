#!/usr/bin/env python3
"""Native PyInstaller + Tauri build. Run on each target OS; no cross compilation."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "apps" / "desktop"
BINARIES = DESKTOP / "src-tauri" / "binaries"


def source_hashes() -> dict[str, str]:
    sources = [ROOT / "packages" / "engine" / "pyproject.toml", ROOT / "requirements-engine.lock", ROOT / "scripts" / "engine_entry.py"]
    sources += [ROOT / "packages" / "engine" / "setup.py", *(ROOT / "docs" / "wiki").rglob("*.md")]
    sources += [path for path in (ROOT / "packages" / "engine" / "src").rglob("*") if path.is_file() and "__pycache__" not in path.parts and not path.suffix == ".pyc" and not any(part.endswith(".egg-info") for part in path.parts)]
    samples = ROOT / "examples" / "agency-ops-seed"
    if samples.exists():
        sources += [path for path in samples.rglob("*") if path.is_file()]
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(sources)}


def file_hashes(paths) -> dict[str, str]:
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths) if path.is_file()}


def web_source_hashes() -> dict[str, str]:
    web = ROOT / "apps" / "web"
    paths = list((web / "src").rglob("*"))
    paths += [path for path in web.iterdir() if path.is_file() and path.suffix in {".json", ".ts", ".html"}]
    paths += [ROOT / "tokens.css", ROOT / "package.json", ROOT / "pnpm-workspace.yaml", ROOT / "pnpm-lock.yaml"]
    return file_hashes(paths)


def run(args: list[str], *, cwd: Path = ROOT) -> None:
    print("+", " ".join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), cwd=cwd, check=True)


def python_path() -> Path:
    env_python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not env_python.exists():
        run([sys.executable, "-m", "venv", str(ROOT / ".venv")])
    return env_python


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-install", action="store_true", help="Use dependencies already installed in repository .venv")
    parser.add_argument("--sidecar-only", action="store_true", help="Build the bundled engine without invoking Tauri")
    parser.add_argument("--reuse-sidecar", action="store_true", help="Rebuild native UI using the source/hash-verified existing sidecar")
    parser.add_argument("--dev", action="store_true", help="Build engine then run tauri dev")
    parser.add_argument("--bundles", help="Tauri bundle formats, e.g. nsis, msi, deb, appimage, dmg")
    args = parser.parse_args()
    if not shutil.which("cargo") or not shutil.which("rustc"):
        parser.error("Rust and the native Tauri system prerequisites must be installed first. See README.md.")
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        parser.error("pnpm is required. Install the packageManager version from package.json, then pnpm install.")
    python = str(python_path())
    if not args.skip_install and not args.reuse_sidecar:
        run([python, "-m", "pip", "install", "-c", str(ROOT / "requirements-engine.lock"), "-e", str(ROOT / "packages" / "engine"), "pyinstaller==6.22.3"])
    triple = subprocess.check_output(["rustc", "--print", "host-tuple"], text=True).strip()
    if not triple or "/" in triple or "\\" in triple:
        raise RuntimeError("rustc did not report a valid host triple")
    build = ROOT / "build" / "desktop"
    build.mkdir(parents=True, exist_ok=True)
    BINARIES.mkdir(parents=True, exist_ok=True)
    extension = ".exe" if os.name == "nt" else ""
    destination = BINARIES / f"open-kiln-engine-{triple}{extension}"
    frozen_sources = source_hashes()
    receipt_path = build / "verification.json"
    if args.reuse_sidecar:
        if not receipt_path.is_file() or not destination.is_file():
            raise RuntimeError("--reuse-sidecar requires a previously verified bundled engine. Build without this option first.")
        previous = json.loads(receipt_path.read_text(encoding="utf-8"))
        if previous.get("target") != triple or previous.get("frozen_engine_smoke") != "passed" or previous.get("source_sha256") != frozen_sources or previous.get("engine_sha256") != hashlib.sha256(destination.read_bytes()).hexdigest():
            raise RuntimeError("Existing sidecar does not match current source hashes. Rebuild without --reuse-sidecar.")
    else:
        command = [
            python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console",
            "--name", "open-kiln-engine", "--distpath", str(build / "dist"),
            "--workpath", str(build / "work"), "--specpath", str(build),
            "--add-data", f"{ROOT / 'docs' / 'wiki'}{os.pathsep}open_kiln/wiki",
            "--collect-all", "open_kiln", "--collect-all", "duckdb",
            "--collect-submodules", "mcp_types", "--copy-metadata", "mcp",
            "--collect-data", "tzdata",
            "--copy-metadata", "httpx2", "--copy-metadata", "httpcore2",
            "--collect-submodules", "uvicorn", "--collect-submodules", "uvicorn.protocols",
        ]
        samples = ROOT / "examples" / "agency-ops-seed"
        if samples.is_dir():
            command += ["--add-data", f"{samples}{os.pathsep}examples/agency-ops-seed"]
        command.append(str(ROOT / "scripts" / "engine_entry.py"))
        run(command)
        if frozen_sources != source_hashes():
            raise RuntimeError("Engine source changed while PyInstaller was running. Re-run the build to bundle the final source.")
        source = build / "dist" / f"open-kiln-engine{extension}"
        if not source.is_file() or source.stat().st_size == 0:
            raise RuntimeError("PyInstaller finished without producing the engine executable")
        shutil.copy2(source, destination)
        destination.chmod(destination.stat().st_mode | 0o111)
    # Smoke the actual frozen executable, not just the source Python module.
    run([str(destination), "--help"])
    run([python, str(ROOT / "scripts" / "smoke_sidecar.py"), str(destination)])
    receipt = {
        "built_at": datetime.now(timezone.utc).isoformat(), "target": triple,
        "pyinstaller_version": subprocess.check_output([python, "-m", "PyInstaller", "--version"], text=True).strip(),
        "engine_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "source_sha256": frozen_sources, "frozen_engine_smoke": "passed",
        "native_bundle": "not_requested" if args.sidecar_only or args.dev else "pending",
    }
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"Bundled engine: {destination}", flush=True)
    if args.sidecar_only:
        return
    run([pnpm, "--filter", "@open-kiln/desktop", "tauri", "icon", str(DESKTOP / "icon.svg"), "--output", str(DESKTOP / "src-tauri" / "icons")])
    tauri = [pnpm, "--filter", "@open-kiln/desktop", "tauri", "dev" if args.dev else "build"]
    if not args.dev:
        # Build once, hash those exact assets, then prevent Tauri's default hook
        # from rebuilding them behind the receipt's back.
        web_sources = web_source_hashes()
        run([pnpm, "--filter", "@open-kiln/web", "build"])
        web_assets = file_hashes((ROOT / "apps" / "web" / "dist").rglob("*"))
        override = build / "tauri-build.json"
        override.write_text(json.dumps({"build": {"beforeBuildCommand": ""}}), encoding="utf-8")
        tauri += ["--config", str(override)]
    if args.bundles and not args.dev:
        tauri += ["--bundles", args.bundles]
    run(tauri)
    if not args.dev:
        if frozen_sources != source_hashes() or web_sources != web_source_hashes() or web_assets != file_hashes((ROOT / "apps" / "web" / "dist").rglob("*")):
            receipt["native_bundle"] = "stale_source_or_assets"
            receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
            raise RuntimeError("Source or built web assets changed during the Tauri build. Re-run to package the final application.")
        bundle_root = DESKTOP / 'src-tauri' / 'target' / 'release' / 'bundle'
        receipt["native_bundle"] = "built"
        receipt["bundle_completed_at"] = datetime.now(timezone.utc).isoformat()
        receipt["web_source_sha256"] = web_sources
        receipt["web_dist_sha256"] = web_assets
        receipt["desktop_source_sha256"] = file_hashes([
            *(DESKTOP / "src-tauri" / "src").rglob("*.rs"),
            DESKTOP / "src-tauri" / "Cargo.toml", DESKTOP / "src-tauri" / "Cargo.lock",
            DESKTOP / "src-tauri" / "tauri.conf.json", DESKTOP / "src-tauri" / "build.rs",
            DESKTOP / "src-tauri" / "capabilities" / "default.json", DESKTOP / "icon.svg",
        ])
        receipt["artifacts"] = {
            path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(bundle_root.rglob("*"))
            if path.is_file() and path.suffix.lower() in {".exe", ".msi", ".dmg", ".deb", ".appimage"}
        }
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(f"Native bundles: {bundle_root}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, OSError, RuntimeError) as error:
        print(f"Desktop build failed: {error}", file=sys.stderr)
        raise SystemExit(1)
