#!/usr/bin/env python3
"""Run repository Python tests with .venv when available."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
venv = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
paths = [str(path) for path in [root / "packages" / "engine" / "tests", root / "tests"] if path.is_dir()]
if not paths:
    raise SystemExit("No test directories found")
raise SystemExit(subprocess.call([str(venv) if venv.is_file() else sys.executable, "-m", "pytest", *paths, "-q", *sys.argv[1:]], cwd=root))
