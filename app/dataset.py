"""Validate the supplied JSON and CSV without external dependencies."""
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CITIES = {"Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"}
ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
RESTAURANT_FIELDS = {"id", "name", "city", "cuisine", "description", "lat", "lng", "rating", "open_hours", "is_open", "price_band"}
DISH_FIELDS = {"id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level", "allergens", "price", "prep_minutes", "rating"}

def require(condition, message):
    if not condition:
        raise ValueError(message)

def load_catalogue(data_dir=DATA_DIR):
    restaurants = json.loads((data_dir / "restaurants.json").read_text())
    dishes = json.loads((data_dir / "dishes.json").read_text())
    require(len(restaurants) == 120, "Expected 120 restaurants")
    require(len(dishes) == 3000, "Expected 3000 dishes")
    require({r["id"] for r in restaurants} == {f"R{i:03d}" for i in range(1,121)}, "Restaurant IDs missing or duplicated")
    require({d["id"] for d in dishes} == {f"D{i:04d}" for i in range(1,3001)}, "Dish IDs missing or duplicated")
    city_counts = Counter(r["city"] for r in restaurants)
    require(city_counts == {c:20 for c in CITIES}, "Expected 20 restaurants per city")
    require(Counter(d["restaurant_id"] for d in dishes) == {r["id"]:25 for r in restaurants}, "Broken restaurant-dish relations")
    for r in restaurants:
        require(set(r) == RESTAURANT_FIELDS and all(v is not None for v in r.values()), f"Invalid restaurant fields: {r['id']}")
        require(type(r["is_open"]) is bool and 1 <= r["price_band"] <= 4 and 0 <= r["rating"] <= 5, f"Invalid restaurant values: {r['id']}")
        require(-90 <= r["lat"] <= 90 and -180 <= r["lng"] <= 180, f"Invalid coordinates: {r['id']}")
    for d in dishes:
        require(set(d) == DISH_FIELDS and all(v is not None for v in d.values()), f"Invalid dish fields: {d['id']}")
        require(d["veg_type"] in {"veg","egg","nonveg"}, f"Invalid veg_type: {d['id']}")
        require(type(d["jain_friendly"]) is bool and (not d["jain_friendly"] or d["veg_type"] == "veg"), f"Invalid Jain flag: {d['id']}")
        require(type(d["price"]) is int and d["price"] > 0 and type(d["prep_minutes"]) is int and d["prep_minutes"] > 0, f"Invalid price/prep: {d['id']}")
        require(type(d["spice_level"]) is int and 0 <= d["spice_level"] <= 5 and 0 <= d["rating"] <= 5, f"Invalid spice/rating: {d['id']}")
        require(isinstance(d["allergens"],list) and set(d["allergens"]) <= ALLERGENS and len(set(d["allergens"])) == len(d["allergens"]), f"Invalid allergens: {d['id']}")
    for name, expected in (("restaurants", restaurants), ("dishes", dishes)):
        with (data_dir / (name+".csv")).open(newline="", encoding="utf-8") as f:
            csv_rows = list(csv.DictReader(f))
        encoded = [{k: ";".join(v) if isinstance(v, list) else str(v) for k,v in row.items()} for row in expected]
        require(csv_rows == encoded, f"CSV/JSON mismatch for {name}")
    intents = json.loads((data_dir / "intents.json").read_text())
    require(len(intents) == 40 and {x["id"] for x in intents} == set(range(1,41)), "Invalid intent set")
    return restaurants, dishes, intents

def city_centres(restaurants):
    return {
        c: (mean(r["lat"] for r in restaurants if r["city"] == c),
            mean(r["lng"] for r in restaurants if r["city"] == c))
        for c in sorted(CITIES)
    }

def main():
    restaurants, dishes, intents = load_catalogue()
    print(f"Validated {len(restaurants)} restaurants, {len(dishes)} dishes and {len(intents)} intents.")
    print("Restaurant opening flags:", dict(Counter(r["is_open"] for r in restaurants)))
    print("Diet counts:", dict(Counter(d["veg_type"] for d in dishes)))
    print("City-centre fallback coordinates:")
    for city, (lat,lng) in city_centres(restaurants).items():
        print(f"  {city}: {lat:.5f}, {lng:.5f}")

if __name__ == "__main__":
    main()
