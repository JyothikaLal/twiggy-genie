"""Deterministic user-turn safety rules; independent of model instructions."""
import re
from functools import lru_cache
from app.commerce_schemas import CartConstraints
from app.dataset import load_catalogue
from app.services.guardrails import merge_constraints

APPROVALS = {
    "yes", "yes please", "yes please confirm", "yes confirm", "yes i confirm", "yeah", "yep", "sure", "okay", "ok", "confirm", "confirm order",
    "confirm the order", "place order", "place the order", "go ahead", "yes go ahead",
    "proceed", "approved", "approve", "i approve", "yes place the order",
    "yes order it", "haan", "ha", "haan ji", "haan kar do", "kar do",
}
DECLINES = {"no", "no thanks", "not now", "cancel", "don't order", "do not order", "stop"}
NUMBERS = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,
           "eight":8,"nine":9,"ten":10,"do":2,"teen":3}
ALLERGY_NAMES = {
    "peanut":r"peanuts?|groundnuts?|moongphali",
    "tree_nut":r"tree[ _-]?nuts?|almonds?|cashews?|walnuts?|pistachios?",
    "dairy":r"dairy|milk|lactose|butter|cheese",
    "gluten":r"gluten|wheat",
    "soy":r"soy(?:a|bean)?s?",
    "egg":r"eggs?",
    "shellfish":r"shell[ _-]?fish|prawns?|shrimp|crabs?|lobster",
}
def normalized(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().casefold().replace("’","'")).strip(" .!?,")

def is_affirmation(text: str) -> bool:
    return re.sub(r"\s+", " ", normalized(text).replace(",", " ")) in APPROVALS

def is_decline(text: str) -> bool:
    return re.sub(r"\s+", " ", normalized(text).replace(",", " ")) in DECLINES

def explicit_restrictions(text: str) -> tuple[CartConstraints,str | None]:
    t=normalized(text)
    blocked=set()
    cue=r"\b(?:no|without|avoid|exclude|allergic\s+to|allergy\s+to|free\s+of)\s+"
    segments=re.findall(cue+r"([^,.;!?]+)",t)
    for key,alias in ALLERGY_NAMES.items():
        if any(re.search(r"\b(?:"+alias+r")\b",part) for part in segments):
            blocked.add(key)
        if re.search(r"\b(?:"+alias+r")(?:\s*[- ]\s*free)\b",t):
            blocked.add(key)
    # Unqualified nuts are conservatively treated as both common nut categories.
    if any(re.search(r"\bnuts?\b",p) and not re.search(r"\b(?:tree|pea)\s*nuts?\b",p) for p in segments):
        blocked.update(("tree_nut","peanut"))
    unknown=None
    if re.search(r"\ballerg(?:ic|y|ies)\b",t) and not blocked:
        unknown="Which ingredient are you allergic to? I can verify peanut, tree nut, dairy, gluten, soy, egg and shellfish in this catalogue."
    elif any(re.search(r"\b(?:sesame|mustard|celery|sulphites|sulfites|fish allergy)\b",p) for p in segments):
        unknown="The catalogue does not reliably label that allergen. Which of the supported allergen categories can I use, or would you prefer not to order?"
    diet=None
    if re.search(r"\bvegan\b",t):
        unknown="The catalogue has no verified vegan flag. Would you like vegetarian options excluding dairy and egg, or should I avoid ordering?"
    if re.search(r"\bjain\b",t): diet="jain"
    elif re.search(r"\beggetarian\b",t): diet="eggetarian"
    elif re.search(r"\b(?:non[ -]?veg(?:etarian)?|nonveg)\b",t): diet="nonveg"
    elif re.search(r"\b(?:veg(?:etarian)?|pure veg)\b",t): diet="veg"
    caps=[]
    for m in re.finditer(r"\b(?:under|below|less than|no more than|at most|up to|within|budget(?:\s+of|\s+is)?|max(?:imum)?)\s*(?:₹|rs\.?\s*|inr\s*)?\s*(\d[\d,]*)(?!\d|,)\s*(?!minutes?\b|mins?\b|hours?\b)",t):
        # Do not mistake a delivery deadline for a rupee budget.
        tail=t[m.end(1):].lstrip()
        if not re.match(r"(?:minutes?|mins?|hours?)\b",tail):
            caps.append(int(m.group(1).replace(",","")))
    caps.extend(int(m.replace(",","")) for m in re.findall(r"(?:₹|rs\.?\s*|inr\s*)\s*(\d[\d,]*)\s*(?:budget|max(?:imum)?|limit)\b",t))
    minutes=[int(m) for m in re.findall(r"\b(\d{1,4})\s*(?:minutes?|mins?)\b",t)]
    if any(n<1 or n>1_000_000 for n in caps) or any(n<1 or n>1440 for n in minutes):
        unknown="What positive rupee budget and delivery time in minutes should I use?"
        caps=[]; minutes=[]
    return CartConstraints(diet=diet,exclude_allergens=sorted(blocked),
        max_total=min(caps) if caps else None,max_eta_minutes=min(minutes) if minutes else None),unknown

def combine(a: CartConstraints,b: CartConstraints) -> CartConstraints:
    return merge_constraints(a,b)

def quantity(text: str, change=False) -> int | None:
    t=normalized(text)
    words="|".join(NUMBERS)
    if change:
        m=re.search(r"\b(?:make (?:it|that)|set (?:it|quantity) to|quantity(?: to)?|change (?:it|quantity) to)\s+(\d+|"+words+r")\b",t)
    else:
        m=re.search(r"\b(?:for|order|get(?: me)?|add|want)\s+(\d+|"+words+r")\b",t)
        if m is None: m=re.match(r"(\d+|"+words+r")\s+(?=[a-z])",t)
    if m is None: return None
    token=m.group(1)
    return int(token) if token.isdigit() else NUMBERS[token]

@lru_cache(maxsize=1)
def lexicon():
    restaurants,dishes,_=load_catalogue()
    names=sorted({re.sub(r"\s*\((?:Regular|Large|Combo|Special)\)$","",d["name"],flags=re.I) for d in dishes},key=len,reverse=True)
    return tuple(names),tuple(sorted({r["name"] for r in restaurants},key=len,reverse=True))

def discovery(text: str) -> dict:
    """Conservative, dataset-aware fallback lexicon. Actual price/eligibility comes from tools."""
    t=normalized(text)
    t=re.sub(r"\bbiryanis\b","biryani",t)
    result={}
    specific_aliases={
        "chicken biryani":"chicken biryani","paneer biryani":"paneer biryani",
        "prawn curry":"prawn curry","egg fried rice":"egg fried rice",
        "masala dosa":"masala dosa","paneer tikka":"paneer tikka",
    }
    dish_names,restaurant_names=lexicon()
    for name in dish_names:
        if re.search(r"(?<!\w)"+re.escape(name.casefold())+r"s?(?!\w)",t):
            result["dish_query"]=name
            break
    if "dish_query" not in result:
        for phrase,query in specific_aliases.items():
            if phrase in t: result["dish_query"]=query; break
    for name in restaurant_names:
        if re.search(r"(?<!\w)"+re.escape(name.casefold())+r"(?!\w)",t):
            result["restaurant_name"]=name; break
    m=re.search(r"\br\d{3}\b",t)
    if m: result["restaurant_id"]=m.group(0).upper()
    if not result.get("restaurant_id") and not result.get("restaurant_name"):
        m=re.search(r"\bfrom\s+([^,.!?]+?)(?:\s+(?:whatever|please|under|within|with)\b|[,.;!?]|$)",t)
        if m:
            requested=m.group(1).strip()
            if requested and requested not in ("anywhere","any restaurant"):
                result["restaurant_name"]=requested[:160]
    m=re.search(r"\bd\d{4}\b",t)
    if m: result["dish_id"]=m.group(0).upper()
    for alias,cuisine in (("south indian","South Indian"),("north indian","North Indian"),
        ("chinese","Chinese"),("dessert","Desserts"),("sweet","Desserts"),("street food","Street Food"),
        ("healthy","Healthy"),("seafood","Seafood"),("biryani","Biryani")):
        if alias in t and "dish_query" not in result and "restaurant_name" not in result:
            result["cuisine"]=cuisine; break
    if re.search(r"\b(?:less spicy|not spicy|mild|non[ -]?spicy)\b",t): result["max_spice_level"]=2
    elif re.search(r"\bspicy\b",t): result["min_spice_level"]=3
    if re.search(r"\b(?:light|salad)\b",t) and not result.get("dish_query") and not result.get("cuisine"):
        result["cuisine"]="Healthy"
    q=quantity(t)
    if q is not None: result["quantity"]=q
    return result

def is_browse(text: str) -> bool:
    t=normalized(text)
    return bool(re.search(r"\b(?:show|list|recommend|suggest|options|menu|what can i|what do you have)\b",t)) and not bool(re.search(r"\b(?:order|add|get me|buy|place)\b",t))

def ambiguous(text: str,filters: dict,restrictions: CartConstraints) -> bool:
    if filters or restrictions!=CartConstraints(): return False
    t=normalized(text)
    return bool(re.fullmatch(r"(?:hi|hello|hey|help|i am hungry|i'm hungry|hungry|(?:order|get me|want|please|i want)?\s*(?:something nice|something good|something|anything|food|a meal|dinner|lunch|breakfast))",t))

def named_conflict(filters: dict,allergens: list[str],diet: str) -> str | None:
    name=str(filters.get("dish_query","")).casefold()
    if not name: return None
    # Do not depend solely on synthetic dataset tags for obvious named ingredients.
    if "shellfish" in allergens and re.search(r"\b(?:prawn|shrimp|crab|lobster)s?\b",name): return "shellfish"
    if "egg" in allergens and re.search(r"\begg\b",name): return "egg"
    if "peanut" in allergens and "peanut" in name: return "peanut"
    if "dairy" in allergens and re.search(r"\b(?:paneer|cheese|milk|butter|rasmalai)\b",name): return "dairy"
    if diet in ("veg","jain","eggetarian") and re.search(r"\b(?:chicken|mutton|prawn|crab|fish|shrimp)\b",name):
        return "your diet"
    if diet in ("veg","jain") and re.search(r"\begg\b",name): return "your diet"
    return None
