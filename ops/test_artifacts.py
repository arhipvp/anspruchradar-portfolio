import unittest

from check_artifacts import disallowed_tracked, forbidden


class ArtifactBoundaryTests(unittest.TestCase):
    def test_nested_working_material_and_credentials(self):
        for name in [".local/plan.md", "backend/.local/note", "app/AGENTS.md",
                     "frontend/.env.production", "secrets/token", "backup.key", "request.log"]:
            with self.subTest(name=name):
                self.assertTrue(forbidden(name))

    def test_product_translations_and_sanitized_examples(self):
        for name in ["frontend/src/messages/de.json", "README.md", ".env.example", "uv.lock"]:
            with self.subTest(name=name):
                self.assertFalse(forbidden(name))

    def test_product_markdown_and_licenses_are_not_blanket_excluded(self):
        for name in ["frontend/src/content/de/privacy.md", "LICENSE.md", "docs/api/README.md"]:
            self.assertFalse(disallowed_tracked(name))
        for name in ["docs/research.md", "frontend/src/content/AGENTS.md", ".local/report.md"]:
            self.assertTrue(disallowed_tracked(name))


if __name__ == "__main__":
    unittest.main()
