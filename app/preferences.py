"""Canonical preferences shared by auth, commerce and MCP."""
from app.dataset import ALLERGENS, CITIES

DIETS = frozenset({"veg", "jain", "eggetarian", "nonveg"})
_CITY_ALIASES = {c.casefold(): c for c in CITIES} | {
    "bangalore": "Bengaluru", "bombay": "Mumbai",
    "new delhi": "Delhi", "madras": "Chennai",
}
_DIET_ALIASES = {
    "vegetarian": "veg", "nonvegetarian": "nonveg",
    "nonveg": "nonveg", "veg": "veg", "jain": "jain",
    "eggetarian": "eggetarian", "egg": "eggetarian",
}
_ALLERGEN_ALIASES = {
    "peanuts": "peanut", "tree_nuts": "tree_nut",
    "eggs": "egg", "milk": "dairy", "soya": "soy",
    "shell_fish": "shellfish",
}

def normalize_city(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("city must be a supported city")
    city = _CITY_ALIASES.get(value.strip().casefold())
    if city is None:
        raise ValueError("city must be Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune")
    return city

def normalize_diet(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("diet must be a supported diet")
    key = value.strip().casefold().replace("-", "").replace("_","").replace(" ","")
    diet = _DIET_ALIASES.get(key)
    if diet not in DIETS:
        raise ValueError("diet must be veg, jain, eggetarian or nonveg")
    return diet

def normalize_allergens(values: list[str]) -> list[str]:
    if not isinstance(values, list) or len(values) > 32:
        raise ValueError("allergens must be a list of at most 32 entries")
    normalized = set()
    for value in values:
        if not isinstance(value, str) or len(value) > 40:
            raise ValueError("each allergen must be a supported allergen string")
        key = value.strip().casefold().replace("-", "_").replace(" ", "_")
        key = _ALLERGEN_ALIASES.get(key, key)
        if key not in ALLERGENS:
            raise ValueError("supported allergens: dairy, gluten, soy, peanut, tree_nut, egg, shellfish")
        normalized.add(key)
    return sorted(normalized)

def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if diet == "jain":
        return veg_type == "veg" and jain_friendly is True
    if diet == "veg":
        return veg_type == "veg"
    if diet == "eggetarian":
        return veg_type in {"veg", "egg"}
    if diet == "nonveg":
        return veg_type in {"veg", "egg", "nonveg"}
    return False

def conflicting_allergens(blocked: list[str], dish_allergens: list[str]) -> list[str]:
    return sorted(set(blocked) & set(dish_allergens))
