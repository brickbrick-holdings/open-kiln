"""PyInstaller entry point. Keep engine CLI behavior shared with python -m open_kiln."""
import runpy

if __name__ == "__main__":
    runpy.run_module("open_kiln", run_name="__main__")
