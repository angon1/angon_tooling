import json
import unittest

import gen_types


class WebTest(unittest.TestCase):
    def test_contract_copy_parses(self):
        self.assertIn("/items", json.loads(gen_types.SPEC.read_text())["paths"])

    def test_types_match_the_copy(self):
        self.assertEqual(gen_types.TARGET.read_text(), gen_types.render())

    def test_types_name_the_schemas(self):
        self.assertIn("export type Item = ", gen_types.render())


if __name__ == "__main__":
    unittest.main()
