"""Pure, shared restrictions for catalogue, cart and later checkout."""
from app.commerce_schemas import CartConstraints, CommerceIssue
from app.preferences import conflicting_allergens, diet_allows

# Allowed dish sets are nested; higher number means a stricter diet.
DIET_RANK = {"nonveg":0,"eggetarian":1,"veg":2,"jain":3}

def tighter_limit(a: int | None, b: int | None) -> int | None:
    values = [v for v in (a,b) if v is not None]
    return min(values) if values else None

def merge_constraints(a: CartConstraints, b: CartConstraints) -> CartConstraints:
    diets = [d for d in (a.diet,b.diet) if d is not None]
    return CartConstraints(
        diet=max(diets,key=DIET_RANK.__getitem__) if diets else None,
        exclude_allergens=sorted(set(a.exclude_allergens) | set(b.exclude_allergens)),
        max_total=tighter_limit(a.max_total,b.max_total),
        max_eta_minutes=tighter_limit(a.max_eta_minutes,b.max_eta_minutes),
    )

def effective_constraints(user, stored: CartConstraints, extra: CartConstraints | None = None) -> CartConstraints:
    profile = CartConstraints(diet=user.diet,exclude_allergens=list(user.allergens))
    return merge_constraints(merge_constraints(profile,stored),extra or CartConstraints())

def dish_issues(user, dish, restaurant, constraints: CartConstraints, eta: int) -> list[CommerceIssue]:
    issues = []
    if restaurant.city != user.city:
        issues.append(CommerceIssue(code="WRONG_CITY",message="Restaurant is outside your delivery city",dish_id=dish.id))
    if not restaurant.is_open:
        issues.append(CommerceIssue(code="RESTAURANT_CLOSED",message="Restaurant is closed",dish_id=dish.id))
    if constraints.diet is not None and not diet_allows(constraints.diet,dish.veg_type,dish.jain_friendly):
        issues.append(CommerceIssue(code="DIET_VIOLATION",message="Dish conflicts with your diet",dish_id=dish.id))
    allergens=conflicting_allergens(constraints.exclude_allergens,dish.allergens)
    if allergens:
        issues.append(CommerceIssue(code="ALLERGEN_CONFLICT",message="Listed allergens: "+", ".join(allergens),dish_id=dish.id))
    if constraints.max_eta_minutes is not None and eta > constraints.max_eta_minutes:
        issues.append(CommerceIssue(code="DELIVERY_ETA_EXCEEDED",message="Dish exceeds the requested delivery time",dish_id=dish.id))
    return issues
