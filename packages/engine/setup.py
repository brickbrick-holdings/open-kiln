"""Include the repository wiki in wheels and source distributions."""

from pathlib import Path
from shutil import copytree

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

ROOT = Path(__file__).resolve().parent
WIKI = ROOT.parent.parent / "docs" / "wiki"
if not WIKI.is_dir():
    WIKI = ROOT / "src" / "open_kiln" / "wiki"


class BuildWithWiki(build_py):
    def run(self):
        super().run()
        copytree(WIKI, Path(self.build_lib) / "open_kiln" / "wiki", dirs_exist_ok=True)


class SourceWithWiki(sdist):
    def make_release_tree(self, base_dir, files):
        super().make_release_tree(base_dir, files)
        copytree(
            WIKI, Path(base_dir) / "src" / "open_kiln" / "wiki", dirs_exist_ok=True
        )


setup(cmdclass={"build_py": BuildWithWiki, "sdist": SourceWithWiki})
