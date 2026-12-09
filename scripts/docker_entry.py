"""Fail closed before exposing the API on a container network interface."""
import os
import sys

token = os.environ.get("OPEN_KILN_TOKEN", "")
if len(token) < 32 or token in {"change-me", "replace-with-a-long-random-token"}:
    sys.exit("OPEN_KILN_TOKEN must contain at least 32 random characters. Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\"")

os.environ["OPEN_KILN_DATA_DIR"] = "/data"
os.environ["OPEN_KILN_WEB_DIR"] = "/app/web"

os.execv(sys.executable, [sys.executable, "-m", "open_kiln", "--host", "0.0.0.0", "--port", "8000", "--data-dir", "/data", "--web-dir", "/app/web"])
