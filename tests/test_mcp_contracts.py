"""Database-independent tool schemas and argument validation."""
import unittest
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from app.tool_contracts import TOOL_SPECS, TOOLS_BY_NAME

class TestMCPContracts(unittest.TestCase):
    def test_exact_eight_tool_names(self):
        self.assertEqual(set(TOOLS_BY_NAME), {
            "search_restaurants", "get_menu", "add_to_cart", "view_cart",
            "preview_order", "place_order", "track_order", "cancel_order",
        })
        self.assertEqual(len(TOOL_SPECS), 8)

    def test_input_output_json_schema(self):
        for spec in TOOL_SPECS:
            with self.subTest(tool=spec.name):
                a, b = spec.input_model.model_json_schema(), spec.output_model.model_json_schema()
                Draft202012Validator.check_schema(a)
                Draft202012Validator.check_schema(b)
                self.assertEqual(a["type"], "object")
                self.assertEqual(b["type"], "object")
                self.assertFalse(a["additionalProperties"])
                self.assertNotIn("user_id", a.get("properties", {}))
                self.assertNotIn("token", a.get("properties", {}))

    def test_ids_required_and_no_price_override(self):
        for name in ("get_menu", "place_order", "track_order", "cancel_order"):
            with self.subTest(tool=name), self.assertRaises(ValidationError):
                TOOLS_BY_NAME[name].input_model.model_validate({}, strict=True)
        with self.assertRaises(ValidationError):
            TOOLS_BY_NAME["add_to_cart"].input_model.model_validate(
                {"dish_id":"D2114", "price":1}, strict=True)

    def test_review_ack_and_quantity_strict(self):
        with self.assertRaises(ValidationError):
            TOOLS_BY_NAME["preview_order"].input_model.model_validate(
                {"review_id":"invalid", "acknowledge_review":"true"}, strict=True)
        with self.assertRaises(ValidationError):
            TOOLS_BY_NAME["add_to_cart"].input_model.model_validate(
                {"dish_id":"D2114", "quantity":"2"}, strict=True)

if __name__ == "__main__":
    unittest.main()
