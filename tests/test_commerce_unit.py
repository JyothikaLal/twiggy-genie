import unittest
from datetime import UTC,datetime,timedelta
from types import SimpleNamespace
from pydantic import ValidationError
from app.commerce_schemas import CartConstraints,CartMutation,SearchFilters
from app.services.eta import haversine_km,estimate_travel,delivery_eta
from app.services.guardrails import merge_constraints,effective_constraints,dish_issues
from app.services.order_status import simulated_status,remaining_eta,simulated_duration

class TestCommerceUnit(unittest.TestCase):
    def test_haversine_and_eta(self):
        self.assertAlmostEqual(haversine_km(0,0,0,1),111.195,places=2)
        self.assertEqual(haversine_km(12,77,12,77),0)
        travel=estimate_travel(12.9680135,77.587095,12.98349,77.57642,25,1.25)
        self.assertEqual(travel.travel_minutes,7)
        self.assertEqual(delivery_eta(12,travel),19)
        with self.assertRaises(ValueError):
            estimate_travel(91,77,12,77)

    def test_constraints_only_tighten(self):
        a=CartConstraints(diet="veg",exclude_allergens=["peanuts"],max_total=300,max_eta_minutes=30)
        b=CartConstraints(diet="nonveg",exclude_allergens=["dairy"],max_total=1000,max_eta_minutes=50)
        merged=merge_constraints(a,b)
        self.assertEqual(merged.diet,"veg")
        self.assertEqual(merged.exclude_allergens,["dairy","peanut"])
        self.assertEqual(merged.max_total,300)
        self.assertEqual(merged.max_eta_minutes,30)
        self.assertEqual(merge_constraints(a,CartConstraints()),a)
        profile=SimpleNamespace(diet="jain",allergens=["soy"])
        effective=effective_constraints(profile,a)
        self.assertEqual(effective.diet,"jain")
        self.assertEqual(effective.exclude_allergens,["peanut","soy"])

    def test_diet_and_allergy_errors(self):
        user=SimpleNamespace(city="Bengaluru")
        dish=SimpleNamespace(id="D0001",veg_type="egg",jain_friendly=False,allergens=["peanut"])
        restaurant=SimpleNamespace(city="Mumbai",is_open=False)
        c=CartConstraints(diet="veg",exclude_allergens=["peanut"],max_eta_minutes=30)
        self.assertEqual({v.code for v in dish_issues(user,dish,restaurant,c,31)},
                         {"WRONG_CITY","RESTAURANT_CLOSED","DIET_VIOLATION","ALLERGEN_CONFLICT","DELIVERY_ETA_EXCEEDED"})

    def test_invalid_mutations(self):
        for payload in (
            {"dish_id":"D0001","quantity":True},{"dish_id":"D0001","quantity":0},
            {"dish_id":"D0001","quantity":100},{"dish_id":"D0001","user_id":"x"},
            {"dish_id":"D0001","price":1},{"operation":"set","dish_id":"D0001"},
            {"operation":"replace","dish_id":"D0001","replace_dish_id":"D0001"},
            {"operation":"clear","dish_id":"D0001"},
            {"operation":"remove","dish_id":"D0001","quantity":1},
            {"dish_id":"D0001","constraints":{"max_total":True}},
            {"dish_id":"D0001","constraints":{"exclude_allergens":["unknown"]}},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                CartMutation.model_validate(payload)
        self.assertEqual(CartMutation(dish_id="D0001").operation,"add")
        self.assertEqual(CartMutation(operation="clear").dish_id,None)

    def test_search_filters(self):
        for payload in ({"min_spice_level":4,"max_spice_level":2},{"max_price":0},{"max_eta_minutes":0},
                        {"limit":21},{"min_rating":6},{"restaurant_id":"invalid"},{"user_id":"x"}):
            with self.subTest(payload=payload),self.assertRaises(ValidationError):
                SearchFilters.model_validate(payload)
        self.assertEqual(SearchFilters(exclude_allergens=["PEANUTS"]).exclude_allergens,["peanut"])

    def test_lifecycle(self):
        start=datetime(2026,1,1,tzinfo=UTC)
        for seconds,expected in ((0,"PLACED"),(3,"ACCEPTED"),(8,"PREPARING"),(22,"OUT_FOR_DELIVERY"),(30,"DELIVERED")):
            with self.subTest(seconds=seconds):
                self.assertEqual(simulated_status("PLACED",start,30,start+timedelta(seconds=seconds),1),expected)
        self.assertEqual(simulated_status("PREPARING",start,30,start,1),"PREPARING")
        self.assertEqual(simulated_status("CANCELLED",start,30,start+timedelta(days=1),1),"CANCELLED")
        self.assertEqual(remaining_eta("DELIVERED",start,30,start,1),0)
        self.assertEqual(remaining_eta("PLACED",start,30,start,1),30)
        self.assertEqual(simulated_duration(10,1),20)
