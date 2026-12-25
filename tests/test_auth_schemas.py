import unittest
from pydantic import ValidationError
from app.auth_schemas import EvalTokenRequest, SignupRequest, ProfilePatch
from app.preferences import conflicting_allergens, diet_allows

class TestAuthSchemas(unittest.TestCase):
    def test_normalize_eval_profile(self):
        payload = EvalTokenRequest(diet="Non-Veg", allergens=["peanuts","PEANUT","tree nuts"], city="bangalore", budget=500)
        self.assertEqual(payload.diet, "nonveg")
        self.assertEqual(payload.allergens, ["peanut","tree_nut"])
        self.assertEqual(payload.city, "Bengaluru")

    def test_invalid_profiles(self):
        base = dict(diet="veg", allergens=[], city="Pune", budget=500)
        for changes in ({"diet":"unknown"},{"city":"Kochi"},{"allergens":["unknown"]},{"allergens":"peanut"},{"budget":0},{"budget":True},{"budget":2.5},{"budget":"500"},{"user_id":"x"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                EvalTokenRequest.model_validate(base | changes)

    def test_required_eval_fields(self):
        with self.assertRaises(ValidationError):
            EvalTokenRequest.model_validate({"city":"Pune"})

    def test_signup_validation(self):
        base = dict(email="Demo@Example.com",password="not-a-real-password",address="Test address",city="Pune")
        self.assertEqual(SignupRequest.model_validate(base).email,"demo@example.com")
        for changes in ({"email":"broken"},{"email":"x@eval.twiggy.invalid"},{"password":"short"},{"lat":12},{"lat":91,"lng":77},{"address":"  "}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                SignupRequest.model_validate(base | changes)

    def test_patch_validation(self):
        self.assertEqual(ProfilePatch().model_dump(exclude_unset=True),{})
        self.assertEqual(ProfilePatch(allergens=[]).model_dump(exclude_unset=True),{"allergens":[]})
        for changes in ({"city":None},{"lat":None,"lng":None},{"lat":12},{"lng":181,"lat":12},{"profile_version":2},{"is_eval":True},{"password":"abcdefgh"}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                ProfilePatch.model_validate(changes)

    def test_diet_and_allergen_helpers(self):
        self.assertTrue(diet_allows("jain","veg",True))
        self.assertFalse(diet_allows("jain","veg",False))
        self.assertFalse(diet_allows("veg","egg",False))
        self.assertTrue(diet_allows("eggetarian","egg",False))
        self.assertFalse(diet_allows("eggetarian","nonveg",False))
        self.assertTrue(diet_allows("nonveg","nonveg",False))
        self.assertFalse(diet_allows("unknown","veg",True))
        self.assertEqual(conflicting_allergens(["peanut","dairy"],["peanut","gluten"]),["peanut"])
