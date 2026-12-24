import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import public_dashboard_data as public


class CodeOnlyDashboardTests(unittest.TestCase):
    def setUp(self):
        public.load_data.cache_clear()
        self.addCleanup(public.load_data.cache_clear)

    def test_each_missing_runtime_asset_fails_closed(self):
        names = ("aggregates.csv", "hourly.csv", "metadata.json")
        for index, name in enumerate(names):
            with self.subTest(asset=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                for preceding in names[:index]:
                    (root / preceding).touch()
                with patch.object(public, "PUBLIC", root):
                    public.load_data.cache_clear()
                    with self.assertRaisesRegex(FileNotFoundError, name):
                        public.load_data()

    def test_health_returns_safe_503_without_runtime_data(self):
        with patch("nicegui.ui.run"):
            app = runpy.run_path(str(public.ROOT / "dashboard" / "app.py"), run_name="__main__")
        with tempfile.TemporaryDirectory() as directory, patch.object(public, "PUBLIC", Path(directory)):
            with self.assertLogs("__main__", level="ERROR") as logs:
                response = app["health"]()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(json.loads(response.body), {
            "status": "unavailable",
            "detail": "Check the public dashboard assets and service logs.",
        })
        self.assertIn("Missing data/public/aggregates.csv", "\n".join(logs.output))
        self.assertNotIn(directory.encode(), response.body)

    def test_health_returns_success_when_loader_succeeds(self):
        with patch("nicegui.ui.run"):
            app = runpy.run_path(str(public.ROOT / "dashboard" / "app.py"), run_name="__main__")
        with patch.dict(app["health"].__globals__, {"load_data": lambda: object()}):
            response = app["health"]()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.body), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
