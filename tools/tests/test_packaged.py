"""An installed Pyrite carries every file it reads beside its code: pyproject.toml's package data names them by folder,
so a new folder of the dashboard's has to be added there (#900)."""
import tomllib
import unittest

from support import CODE_ROOT

PACKAGES = ("pyrite", "drillcore")


class PackageData(unittest.TestCase):
    def test_every_file_beside_the_code_is_packaged(self):
        config = tomllib.loads((CODE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        named = config["tool"]["setuptools"]["package-data"]
        for package in PACKAGES:
            folder = CODE_ROOT / "tools" / package
            carried = {path for pattern in named[package] for path in folder.glob(pattern)}
            left = {path.relative_to(folder).as_posix() for path in folder.rglob("*")
                    if path.is_file() and path.suffix not in (".py", ".pyc") and path not in carried}
            with self.subTest(package):
                self.assertEqual(left - {"mirror.txt"}, set())
