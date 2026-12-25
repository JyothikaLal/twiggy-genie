from sqlalchemy import select, func, inspect
from app.db import SessionLocal, engine
from app.models import Restaurant, Dish

def test_seed_and_schema():
    expected_tables = {"users","api_tokens","restaurants","dishes","carts","cart_items","orders","order_items","order_confirmations","chat_sessions","chat_messages","tool_call_logs"}
    assert expected_tables <= set(inspect(engine).get_table_names())
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000
        assert db.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(True))) == 111
        assert db.get(Restaurant, "R001").name == "Chaat Hub 1"
        assert db.get(Dish, "D0001").restaurant_id == "R001"
        assert db.get(Dish, "D2114").price == 272
