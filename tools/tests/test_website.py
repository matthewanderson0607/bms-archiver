import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stamp


class PagesTest(unittest.TestCase):
    def test_links_match_the_files(self):
        for page in stamp.ROOT.glob("*.html"):
            self.assertEqual(page.read_text("utf-8"), stamp.stamped(page), "run python3 tools/stamp.py")


if __name__ == "__main__":
    unittest.main()
