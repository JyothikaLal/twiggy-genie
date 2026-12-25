import unittest
from collections import Counter
from app.dataset import load_catalogue, city_centres

class DatasetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.restaurants, cls.dishes, cls.intents = load_catalogue()

    def test_catalogue(self):
        self.assertEqual(len(self.restaurants), 120)
        self.assertEqual(len(self.dishes), 3000)
        self.assertEqual(len(self.intents), 40)
        self.assertEqual(sum(r["is_open"] for r in self.restaurants), 111)

    def test_known_diet_counts(self):
        self.assertEqual(Counter(d["veg_type"] for d in self.dishes), {"veg":2032,"egg":193,"nonveg":775})
        self.assertEqual(sum(d["jain_friendly"] for d in self.dishes), 768)
        self.assertEqual(sum(d["spice_level"] == 0 for d in self.dishes), 430)

    def test_ids_and_cities(self):
        self.assertEqual(self.restaurants[0]["id"], "R001")
        self.assertEqual(self.dishes[0]["id"], "D0001")
        centres = city_centres(self.restaurants)
        self.assertEqual(len(centres), 6)
        self.assertAlmostEqual(centres["Bengaluru"][0], 12.96801, places=5)

if __name__ == "__main__":
    unittest.main()
