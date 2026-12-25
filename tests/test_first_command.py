import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FirstCommandTests(unittest.TestCase):
    def test_first_command_installs_what_model_imports_and_no_more(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        first = re.search(r"python -m pip install (.+?) && python model\.py", readme).group(1)
        installed = {re.split(r"[<>=]", part.strip('"'))[0] for part in first.split()}
        source = (ROOT / "model.py").read_text(encoding="utf-8")
        imported = set(re.findall(r"^\s*(?:from|import) (requests|parlay_api|pandas|numpy|sklearn|matplotlib)",
                                  source, re.M))
        self.assertEqual(installed, {name.replace("_", "-") for name in imported})


if __name__ == "__main__":
    unittest.main()
