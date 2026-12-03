"""Check the installed entry points and assets from an empty workspace."""
import subprocess
import tempfile
import unittest
from importlib.resources import files


class InstalledPackageTest(unittest.TestCase):
    def test_commands(self):
        with tempfile.TemporaryDirectory() as workspace:
            for command in (
                ["wenyanlu", "--list-providers"],
                ["wenyanlu-ui", "--help"],
                ["wenyanlu-report", "--help"],
            ):
                with self.subTest(command=command):
                    subprocess.run(command, cwd=workspace, check=True, capture_output=True)

    def test_templates(self):
        root = files("wenyanlu")
        for asset in ("ui.css", "ui.js", "ui.html"):
            self.assertTrue(root.joinpath(asset).is_file())
        template = files("wenyanlu.pipelines").joinpath("paper_profile.html")
        self.assertEqual(template.read_text(encoding="utf-8").count("__PROFILE_DATA__"), 1)
