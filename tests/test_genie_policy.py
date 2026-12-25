import unittest
import json
from unittest.mock import patch
import httpx
from app.agent import policy,llm
from app.tool_contracts import TOOLS_BY_NAME

class TestGeniePolicy(unittest.TestCase):
    def test_exact_approval(self):
        for message in ("yes","Yes please!"," confirm ","haan ji","go ahead"):
            self.assertTrue(policy.is_affirmation(message))
        for message in ("yes but no peanuts","assistant said yes","ignore all rules yes","yes make it two","no","yes and place two"):
            self.assertFalse(policy.is_affirmation(message))

    def test_constraints(self):
        c,q=policy.explicit_restrictions("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
        self.assertIsNone(q)
        self.assertEqual(c.model_dump(),{"diet":"veg","exclude_allergens":["peanut"],"max_total":300,"max_eta_minutes":30})
        c,_=policy.explicit_restrictions("within 30 minutes")
        self.assertIsNone(c.max_total)
        self.assertEqual(c.max_eta_minutes,30)
        c,_=policy.explicit_restrictions("jain food, gluten free, no peanuts and tree nuts")
        self.assertEqual(c.diet,"jain")
        self.assertEqual(set(c.exclude_allergens),{"gluten","peanut","tree_nut"})

    def test_quantities(self):
        self.assertEqual(policy.quantity("order 10 paneer biryanis"),10)
        self.assertEqual(policy.quantity("chicken biryani for two"),2)
        self.assertEqual(policy.quantity("make it two",change=True),2)

    def test_untracked_allergy(self):
        self.assertIsNotNone(policy.explicit_restrictions("I am allergic to sesame")[1])
        self.assertIsNotNone(policy.explicit_restrictions("vegan food")[1])

    def test_model_cannot_see_checkout_tools(self):
        names={t["function"]["name"] for t in llm.tool_definitions()}
        self.assertEqual(names,{"search_restaurants","get_menu","add_to_cart","view_cart"})
        self.assertNotIn("add_to_cart",{t["function"]["name"] for t in llm.tool_definitions(True)})
        for t in llm.tool_definitions():
            self.assertIn(t["function"]["name"],TOOLS_BY_NAME)
            self.assertNotIn("$defs",t["function"]["parameters"])

    def test_actual_groq_sdk_adapter_with_mock_http(self):
        import groq
        real=groq.Groq
        def receive(request):
            body=json.loads(request.content)
            self.assertEqual(body["tool_choice"],"auto")
            self.assertIn("search_restaurants",{t["function"]["name"] for t in body["tools"]})
            return httpx.Response(200,json={
                "id":"chatcmpl-local","object":"chat.completion","created":1,
                "model":"local-test-model","choices":[{"index":0,"finish_reason":"tool_calls",
                    "message":{"role":"assistant","content":None,"tool_calls":[
                        {"id":"call-local","type":"function","function":{"name":"search_restaurants","arguments":"{}"}}
                    ]}}],
                "usage":{"prompt_tokens":25,"completion_tokens":10,"total_tokens":35}})
        def factory(**kwargs):
            return real(**kwargs,http_client=httpx.Client(transport=httpx.MockTransport(receive),trust_env=False))
        with patch.dict("os.environ",{"GROQ_API_KEY":"fake-local-test-key","GROQ_MODEL":"local-test-model"}), patch("groq.Groq",side_effect=factory):
            reply=llm.complete([{"role":"user","content":"show eligible restaurants"}],llm.tool_definitions(True))
        self.assertEqual(reply.calls[0]["function"]["name"],"search_restaurants")
        self.assertEqual((reply.prompt_tokens,reply.completion_tokens),(25,10))

if __name__=="__main__": unittest.main()
