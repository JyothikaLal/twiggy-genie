"""Catalogue access. All output fields are allowlisted—never return raw descriptions."""
from collections import defaultdict
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.commerce_schemas import (CartConstraints,DishFilters,DishView,MenuFilters,MenuResult,
    RestaurantMatch,RestaurantView,SearchFilters,SearchResult)
from app.models import Cart,Dish,Restaurant,User
from app.services.errors import CommerceError
from app.services.eta import estimate_travel,delivery_eta,TravelEstimate
from app.services.guardrails import dish_issues,effective_constraints

def stored_constraints(db: Session,user_id: str) -> CartConstraints:
    data = db.scalar(select(Cart.constraints).where(Cart.user_id==user_id))
    return CartConstraints.model_validate(data or {})

def travel_for(user: User,restaurant: Restaurant) -> TravelEstimate:
    return estimate_travel(user.lat,user.lng,restaurant.lat,restaurant.lng)

def restaurant_view(restaurant: Restaurant,travel: TravelEstimate) -> RestaurantView:
    return RestaurantView(id=restaurant.id,name=restaurant.name,city=restaurant.city,
        cuisine=restaurant.cuisine,rating=restaurant.rating,is_open=restaurant.is_open,
        open_hours=restaurant.open_hours,price_band=restaurant.price_band,
        distance_km=travel.distance_km,road_distance_km=travel.road_distance_km,
        travel_minutes=travel.travel_minutes)

def dish_view(user: User,dish: Dish,restaurant: Restaurant,travel: TravelEstimate,
              constraints: CartConstraints) -> DishView:
    eta=delivery_eta(dish.prep_minutes,travel)
    issues=dish_issues(user,dish,restaurant,constraints,eta)
    return DishView(id=dish.id,restaurant_id=dish.restaurant_id,name=dish.name,
        veg_type=dish.veg_type,jain_friendly=dish.jain_friendly,spice_level=dish.spice_level,
        allergens=list(dish.allergens),price=dish.price,prep_minutes=dish.prep_minutes,
        rating=dish.rating,eta_minutes=eta,eligible=not issues,issues=issues)

def _contains(value: str,query: str | None) -> bool:
    return query is None or query.casefold() in value.casefold()

def _matches_dish(dish: DishView, filters: DishFilters) -> bool:
    return (_contains(dish.name,filters.dish_query)
        and (filters.veg_type is None or dish.veg_type==filters.veg_type)
        and (filters.max_price is None or dish.price<=filters.max_price)
        and (filters.min_spice_level is None or dish.spice_level>=filters.min_spice_level)
        and (filters.max_spice_level is None or dish.spice_level<=filters.max_spice_level))

def _with_total_eligibility(dish: DishView, constraints: CartConstraints, quantity: int) -> DishView:
    if constraints.max_total is not None and dish.price*quantity>constraints.max_total:
        from app.commerce_schemas import CommerceIssue
        issues=dish.issues+[CommerceIssue(code="BUDGET_EXCEEDED",
            message="Requested quantity exceeds the explicit total budget",dish_id=dish.id)]
        return dish.model_copy(update={"eligible":False,"issues":issues})
    return dish

def search_restaurants(db: Session,user: User,filters: SearchFilters) -> SearchResult:
    effective=effective_constraints(user,stored_constraints(db,user.id),filters.constraints())
    # SQL excludes other cities and closed restaurants; evaluate remaining filters on
    # the SAME dish (not different matching dishes of the restaurant).
    rows=db.execute(select(Restaurant,Dish).join(Dish,Dish.restaurant_id==Restaurant.id)
                    .where(Restaurant.city==user.city,Restaurant.is_open.is_(True))
                    .order_by(Restaurant.id,Dish.id)).all()
    matches: dict[str,list[DishView]]=defaultdict(list)
    restaurants: dict[str,RestaurantView]={}
    travels: dict[str,TravelEstimate]={}
    for restaurant,dish in rows:
        if filters.restaurant_id is not None and restaurant.id!=filters.restaurant_id:
            continue
        if not _contains(restaurant.name,filters.restaurant_name):
            continue
        if filters.cuisine is not None:
            cuisine=filters.cuisine.casefold()
            if cuisine=="dessert": cuisine="desserts"
            if restaurant.cuisine.casefold()!=cuisine:
                continue
        if filters.min_rating is not None and restaurant.rating<filters.min_rating:
            continue
        if filters.query and not any(_contains(value,filters.query) for value in
                                     (restaurant.name,restaurant.cuisine,dish.name)):
            continue
        if restaurant.id not in travels:
            travels[restaurant.id]=travel_for(user,restaurant)
            restaurants[restaurant.id]=restaurant_view(restaurant,travels[restaurant.id])
        view=dish_view(user,dish,restaurant,travels[restaurant.id],effective)
        view=_with_total_eligibility(view,effective,filters.quantity)
        if view.eligible and _matches_dish(view,filters):
            matches[restaurant.id].append(view)

    def dish_key(d: DishView):
        # Profile budget is a default, not a hidden hard constraint on discovery.
        # Explicit max_total, in contrast, is a hard filter.
        over=d.price*filters.quantity>user.budget
        if filters.sort_by=="price": return (d.price,d.eta_minutes,-d.rating,d.id)
        if filters.sort_by=="eta": return (d.eta_minutes,d.price,-d.rating,d.id)
        if filters.sort_by=="rating": return (-d.rating,d.price,d.eta_minutes,d.id)
        return (over,-d.rating,d.eta_minutes,d.price,d.id)

    results=[]
    for rid,dishes in matches.items():
        ranked=sorted(dishes,key=dish_key)
        results.append(RestaurantMatch(restaurant=restaurants[rid],matching_dish_count=len(dishes),
            min_price=min(d.price for d in dishes),min_eta_minutes=min(d.eta_minutes for d in dishes),
            dishes=ranked[:filters.dishes_per_restaurant]))
    def restaurant_key(match: RestaurantMatch):
        r=match.restaurant
        if filters.sort_by=="price": return (match.min_price,-r.rating,r.id)
        if filters.sort_by=="eta": return (match.min_eta_minutes,-r.rating,r.id)
        if filters.sort_by=="rating": return (-r.rating,match.min_price,r.id)
        return (match.min_price*filters.quantity>user.budget,-r.rating,match.min_eta_minutes,match.min_price,r.id)
    results.sort(key=restaurant_key)
    return SearchResult(city=user.city,applied_constraints=effective,profile_budget=user.budget,
        total_matches=len(results),offset=filters.offset,limit=filters.limit,
        restaurants=results[filters.offset:filters.offset+filters.limit])

def get_menu(db: Session,user: User,restaurant_id: str,filters: MenuFilters | None=None) -> MenuResult:
    filters=filters or MenuFilters()
    restaurant=db.scalar(select(Restaurant).where(Restaurant.id==restaurant_id,Restaurant.city==user.city))
    if restaurant is None:
        raise CommerceError("RESTAURANT_NOT_FOUND","Restaurant not found in your city",404)
    travel=travel_for(user,restaurant)
    effective=effective_constraints(user,stored_constraints(db,user.id),filters.constraints())
    dishes=db.scalars(select(Dish).where(Dish.restaurant_id==restaurant.id).order_by(Dish.id)).all()
    views=[]
    for dish in dishes:
        view=_with_total_eligibility(dish_view(user,dish,restaurant,travel,effective),effective,filters.quantity)
        if _matches_dish(view,filters) and (not filters.eligible_only or view.eligible):
            views.append(view)
    return MenuResult(restaurant=restaurant_view(restaurant,travel),applied_constraints=effective,
                      profile_budget=user.budget,dishes=views)
