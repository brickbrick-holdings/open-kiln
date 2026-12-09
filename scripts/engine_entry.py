"""PyInstaller entry point. Keep engine CLI behavior shared with python -m open_kiln."""
import runpy
import sys

if __name__ == "__main__":
    if sys.argv[1:2] == ["--mcp-stdio"]:
        del sys.argv[1]
        from open_kiln.mcp_server import main
        main()
    else:
        runpy.run_module("open_kiln", run_name="__main__")
