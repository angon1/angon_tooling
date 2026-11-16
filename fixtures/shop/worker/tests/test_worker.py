import unittest

import worker


class WorkerTest(unittest.TestCase):
    def test_total(self):
        self.assertEqual(worker.total([{"price": 0.5}, {"price": 0.7}]), 1.2)


if __name__ == "__main__":
    unittest.main()
