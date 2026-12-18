"""Deployment routing checks without a database or external API calls."""

from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase, override_settings


@override_settings(ROOT_URLCONF="config.urls_deploy")
class DeploymentRoutingTests(SimpleTestCase):
    def test_health_does_not_require_database(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_vue_deep_links_and_cache(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index.html").write_text("<main>Vue app</main>", encoding="utf-8")
            with override_settings(WHITENOISE_ROOT=root):
                for path in ("/", "/companies", "/companies/1", "/mypage", "/insights/2/edit", "/login"):
                    with self.subTest(path=path):
                        response = self.client.get(path)
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response["Cache-Control"], "no-cache")
                        self.assertIn(b"Vue app", b"".join(response.streaming_content))

    def test_api_and_asset_typo_are_not_spa(self):
        for path in ("/api/missing/", "/assets/missing.js", "/unknown"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_missing_build_is_not_success(self):
        with TemporaryDirectory() as directory:
            with override_settings(WHITENOISE_ROOT=Path(directory)):
                self.assertEqual(self.client.get("/").status_code, 404)
