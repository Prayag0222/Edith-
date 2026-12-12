import unittest
from unittest.mock import MagicMock
from pathlib import Path
from app.extensions.registry.skill_builder import SkillBuilder

class TestSkillBuilder(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path("test_extensions")
        self.test_dir.mkdir(exist_ok=True)
        self.mock_llm = MagicMock()
        self.builder = SkillBuilder(str(self.test_dir), llm_client=self.mock_llm)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.test_dir)

    def test_generate_skill(self):
        skill = self.builder.generate_skill("email", "Send emails")
        self.assertEqual(skill["id"], "skill-email")
        self.assertEqual(skill["capabilities"], ["email"])
        self.assertIn("Refined", skill["instructions"])

    def test_save_skill(self):
        skill = self.builder.generate_skill("email", "Send emails")
        path = self.builder.save_skill(skill)
        self.assertTrue(Path(path).exists())
        self.assertTrue((Path(path) / "manifest.json").exists())

if __name__ == "__main__":
    unittest.main()
