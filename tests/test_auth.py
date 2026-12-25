"""Local PostgreSQL integration tests. Run only against the dedicated test/dev DB."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from app.auth import hash_token
from app.db import SessionLocal
from app.main import app
from app.models import ApiToken, Cart, User

def bearer(token: str):
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def accounts():
    created_ids = set()
    with TestClient(app) as client:
        def register(diet="veg", city="Bengaluru"):
            payload = {
                "email": f"auth-test-{uuid4().hex}@example.test", "password": "Test-only-password-12",
                "city": city, "address": "Integration test address", "diet": diet,
                "allergens": ["peanuts"], "budget": 500,
            }
            response = client.post("/api/auth/signup", json=payload)
            assert response.status_code == 201, response.text
            data = response.json()
            created_ids.add(data["profile"]["id"])
            return data, payload
        def eval_user(**overrides):
            payload = {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500} | overrides
            response = client.post("/api/eval/token", json=payload)
            assert response.status_code == 200, response.text
            assert set(response.json()) == {"token"}
            token = response.json()["token"]
            # Track only the specific test account, not every evaluator user.
            with SessionLocal() as db:
                row = db.get(ApiToken, hash_token(token))
                assert row is not None
                created_ids.add(row.user_id)
            return token
        try:
            yield client, register, eval_user
        finally:
            if created_ids:
                with SessionLocal.begin() as db:
                    db.execute(delete(User).where(User.id.in_(created_ids)))

def test_signup_secure_storage_and_cart(accounts):
    client, register, _ = accounts
    auth, payload = register()
    profile = auth["profile"]
    assert auth["token_type"] == "bearer"
    assert "password_hash" not in profile
    assert "password" not in profile
    assert profile["allergens"] == ["peanut"]
    assert profile["is_eval"] is False
    assert profile["profile_version"] == 0
    assert profile["lat"] == pytest.approx(12.96801, abs=1e-5)
    assert profile["lng"] == pytest.approx(77.58710, abs=1e-5)
    with SessionLocal() as db:
        user = db.get(User,profile["id"])
        assert user.password_hash.startswith("$argon2")
        assert user.password_hash != payload["password"]
        token = db.get(ApiToken, hash_token(auth["token"]))
        assert token.user_id == user.id
        assert token.token_hash != auth["token"]
        assert token.expires_at > datetime.now(UTC)
        cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
        assert cart is not None and cart.version == 0 and cart.constraints == {}

def test_duplicate_email_case_insensitive(accounts):
    client, register, _ = accounts
    _, payload = register()
    assert client.post("/api/auth/signup", json=payload | {"email":payload["email"].upper()}).status_code == 409

def test_login_correct_and_wrong_credentials(accounts):
    client, register, _ = accounts
    auth, payload = register()
    credentials = {"email":payload["email"].upper(),"password":payload["password"]}
    result = client.post("/api/auth/login",json=credentials)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["profile"]["id"] == auth["profile"]["id"]
    assert result.json()["token"] != auth["token"]
    for change in ({"password":"not-the-password"},{"email":"missing@example.test"}):
        error = client.post("/api/auth/login",json=credentials | change)
        assert error.status_code == 401
        assert error.json()["detail"] == "Invalid email or password"

def test_eval_fresh_users_and_exact_response(accounts):
    client, _, eval_user = accounts
    tokens = [eval_user(diet=diet) for diet in ["veg","veg","jain","eggetarian","nonveg"]]
    profiles = [client.get("/api/profile",headers=bearer(token)).json() for token in tokens]
    assert len({p["id"] for p in profiles}) == len(tokens)
    assert len(set(tokens)) == len(tokens)
    assert [p["diet"] for p in profiles] == ["veg","veg","jain","eggetarian","nonveg"]
    with SessionLocal() as db:
        for p in profiles:
            assert p["is_eval"] and p["allergens"] == ["peanut"] and p["budget"] == 500
            assert db.get(User,p["id"]).password_hash is None
            assert db.scalar(select(Cart).where(Cart.user_id==p["id"])) is not None
    assert client.post("/api/auth/login",json={"email":profiles[0]["email"],"password":"any-password"}).status_code == 401

def test_missing_invalid_expired_tokens(accounts):
    client, _, eval_user = accounts
    for headers in ({}, {"Authorization":"Basic abc"}, bearer("not-a-valid-token")):
        r=client.get("/api/profile",headers=headers)
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"
    token = eval_user()
    with SessionLocal.begin() as db:
        row = db.get(ApiToken,hash_token(token))
        row.expires_at = datetime.now(UTC)-timedelta(seconds=1)
    assert client.get("/api/profile",headers=bearer(token)).status_code == 401

def test_logout_only_current_token(accounts):
    client, register, _ = accounts
    auth,payload = register()
    another=client.post("/api/auth/login",json={k:payload[k] for k in ("email","password")}).json()
    assert client.post("/api/auth/logout",headers=bearer(auth["token"])).status_code == 204
    assert client.get("/api/profile",headers=bearer(auth["token"])).status_code == 401
    assert client.get("/api/profile",headers=bearer(another["token"])).status_code == 200

def test_profile_update_isolation_and_versions(accounts):
    client, _, eval_user = accounts
    a,b=eval_user(),eval_user()
    original=client.get("/api/profile",headers=bearer(b)).json()
    changed=client.patch("/api/profile",headers=bearer(a),json={"diet":"jain","allergens":["tree nuts"],"budget":750,"city":"Pune"})
    assert changed.status_code == 200,changed.text
    profile=changed.json()
    assert profile["diet"] == "jain" and profile["allergens"] == ["tree_nut"]
    assert profile["budget"] == 750 and profile["city"] == "Pune"
    assert profile["profile_version"] == 1
    assert profile["lat"] == pytest.approx(18.51159, abs=1e-5)
    assert profile["lng"] == pytest.approx(73.87447, abs=1e-5)
    noop=client.patch("/api/profile",headers=bearer(a),json={"budget":750})
    assert noop.json()["profile_version"] == 1
    # Prevent body-selected ownership and changes to security-controlled fields.
    for invalid in ({"user_id":original["id"]},{"id":original["id"]},{"is_eval":False},{"profile_version":0},{"allergens":None}):
        assert client.patch("/api/profile",headers=bearer(a),json=invalid).status_code == 422
    assert client.get("/api/profile",headers=bearer(b)).json() == original

def test_profile_coordinates(accounts):
    client, _, eval_user = accounts
    token=eval_user()
    r=client.patch("/api/profile",headers=bearer(token),json={"lat":12.9,"lng":77.5,"address":"New address"})
    assert r.status_code == 200
    assert (r.json()["lat"],r.json()["lng"]) == (12.9,77.5)
    r=client.patch("/api/profile",headers=bearer(token),json={"address":"Changed address"})
    assert r.status_code == 200
    assert r.json()["lat"] == pytest.approx(12.96801, abs=1e-5)
    assert client.patch("/api/profile",headers=bearer(token),json={"lat":12.9}).status_code == 422

def test_invalid_eval_profile_and_password_not_echoed(accounts):
    client, _, _ = accounts
    base={"diet":"veg","allergens":[],"city":"Bengaluru","budget":500}
    for change in ({"diet":"bad"},{"city":"Kochi"},{"budget":-1},{"budget":True},{"allergens":["unknown"]},{"email":"x@example.test"}):
        assert client.post("/api/eval/token",json=base | change).status_code == 422
    bad_password="secret" # below minimum
    r=client.post("/api/auth/signup",json=base | {"email":"invalid@example.test","address":"x","password":bad_password})
    assert r.status_code == 422
    assert bad_password not in r.text
