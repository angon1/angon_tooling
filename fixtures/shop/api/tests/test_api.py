import unittest

import app
import export_openapi


class ApiTest(unittest.TestCase):
    def setUp(self):
        del app.ITEMS[2:]

    def test_list_and_get(self):
        self.assertEqual(len(app.handle("get", "/items").body), 2)
        self.assertEqual(app.handle("get", "/items/1").body["name"], "apple")
        self.assertEqual(app.handle("get", "/items/99").status, 404)

    def test_create(self):
        res = app.handle("post", "/items", {"name": "plum", "price": 1.0})
        self.assertEqual((res.status, res.body["id"]), (201, 3))

    def test_openapi_json_is_current(self):
        self.assertEqual(export_openapi.TARGET.read_text(), export_openapi.render())


if __name__ == "__main__":
    unittest.main()
