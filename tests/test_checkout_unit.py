import unittest
from datetime import UTC,datetime,timedelta
from pydantic import ValidationError
from app.checkout_schemas import CheckoutPreview,PlaceOrderRequest,PreviewOrderRequest,review_reasons_for
from app.commerce_schemas import CartConstraints,CartView

def fake_cart(total=272,budget=500):
    # A minimal typed snapshot is enough to exercise checkout response invariants.
    return CartView(cart_id="cart-test",version=1,profile_version=0,restaurant_id="R085",
        restaurant_name="Sweet Corner 85",items=[],item_count=1,total=total,eta_minutes=19,
        constraints=CartConstraints(),effective_constraints=CartConstraints(diet="veg"),
        profile_budget=budget,requires_budget_approval=total>budget,
        requires_large_order_approval=total>2000,ready_for_preview=True,issues=[])

def response_data(cart):
    return dict(cart=cart,total=cart.total,eta_minutes=cart.eta_minutes,delivery_city="Bengaluru",
        delivery_address="test address",message="test",expires_at=datetime.now(UTC)+timedelta(minutes=5),
        review_reasons=review_reasons_for(cart))

class TestCheckoutUnit(unittest.TestCase):
    def test_preview_request_no_review(self):
        self.assertIsNone(PreviewOrderRequest().review_id)
        self.assertFalse(PreviewOrderRequest().acknowledge_review)

    def test_review_ack_must_be_explicit(self):
        self.assertTrue(PreviewOrderRequest(review_id="challenge",acknowledge_review=True).acknowledge_review)
        for payload in ({"review_id":"challenge"},{"acknowledge_review":True},
            {"review_id":"challenge","acknowledge_review":"true"},
            {"review_id":"","acknowledge_review":True},
            {"review_id":"challenge","acknowledge_review":True,"user_id":"x"}):
            with self.subTest(payload=payload),self.assertRaises(ValidationError):
                PreviewOrderRequest.model_validate(payload)

    def test_place_only_accepts_confirmation_id(self):
        self.assertEqual(PlaceOrderRequest(confirmation_id="opaque").confirmation_id,"opaque")
        for payload in ({},{"confirmation_id":""},{"confirmation_id":123},
                        {"confirmation_id":"opaque","total":1},{"confirmation_id":"opaque","user_id":"x"},
                        {"confirmation_id":"opaque","acknowledge_review":True}):
            with self.subTest(payload=payload),self.assertRaises(ValidationError):
                PlaceOrderRequest.model_validate(payload)

    def test_review_reasons_thresholds(self):
        self.assertEqual(review_reasons_for(fake_cart(500,500)),[])
        self.assertEqual(review_reasons_for(fake_cart(2000,2000)),[])
        self.assertEqual(review_reasons_for(fake_cart(501,500)),["PROFILE_BUDGET_EXCEEDED"])
        self.assertEqual(review_reasons_for(fake_cart(2001,5000)),["LARGE_ORDER"])
        self.assertEqual(review_reasons_for(fake_cart(2001,500)),["PROFILE_BUDGET_EXCEEDED","LARGE_ORDER"])

    def test_exclusive_preview_tokens(self):
        large=response_data(fake_cart(2176,500))
        review=CheckoutPreview(**large,status="ADDITIONAL_APPROVAL_REQUIRED",review_id="review",
            requires_additional_approval=True)
        self.assertIsNone(review.confirmation_id)
        final=CheckoutPreview(**large,status="CONFIRMATION_REQUIRED",confirmation_id="final",
            requires_additional_approval=False,review_acknowledged=True)
        self.assertIsNone(final.review_id)
        with self.assertRaises(ValidationError):
            CheckoutPreview(**large,status="ADDITIONAL_APPROVAL_REQUIRED",review_id="review",
                confirmation_id="final",requires_additional_approval=True)
        with self.assertRaises(ValidationError):
            CheckoutPreview(**large,status="CONFIRMATION_REQUIRED",confirmation_id="final",
                requires_additional_approval=False)
        small=response_data(fake_cart())
        with self.assertRaises(ValidationError):
            CheckoutPreview(**(small|{"total":1}),status="CONFIRMATION_REQUIRED",confirmation_id="final",
                requires_additional_approval=False)
