"""Collecting udhar: settings, optional voice proof, reminders to customers, the customer's own khata link."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import reset_demo_shop, shop_client


@pytest.fixture(scope="module", autouse=True)
def fresh():
    reset_demo_shop()
    reset_demo_shop("shop_patel", seed="kirana")
    yield


shop = shop_client()
other = shop_client("patel", "patel@123")
anon = TestClient(app)


def say(text, lang="en-IN"):
    return shop.post("/api/voice/process", json={"transcript": text, "language": lang}).json()["data"]


def confirm(d):
    return shop.post("/api/voice/confirm", json={"interaction_id": d["interaction_id"], "confirmed": True}).json()["data"]


# ---------------------------------------------------------------- settings
def test_upi_id_is_validated_and_saved():
    assert shop.put("/api/shop/profile", json={"upi_id": "not a upi id"}).status_code == 400
    p = shop.put("/api/shop/profile", json={"upi_id": "nandani@okaxis"}).json()["data"]
    assert p["upi_id"] == "nandani@okaxis"
    assert shop.get("/api/shop/profile").json()["data"]["upi_id"] == "nandani@okaxis"
    assert other.get("/api/shop/profile").json()["data"]["upi_id"] == ""  # per shop


def test_voice_proof_only_when_the_shop_wants_it():
    shop.put("/api/shop/profile", json={"signature_mode": "above", "signature_min": 1000})
    assert confirm(say("Priya ko 500 udhar likho"))["executed_result"]["signature_request"] is None
    assert confirm(say("Priya ko 1500 udhar likho"))["executed_result"]["signature_request"] is not None
    shop.put("/api/shop/profile", json={"signature_mode": "never"})
    assert confirm(say("Priya ko 5000 udhar likho"))["executed_result"]["signature_request"] is None
    shop.put("/api/shop/profile", json={"signature_mode": "always"})
    assert confirm(say("Priya ko 100 udhar likho"))["executed_result"]["signature_request"] is not None


# ---------------------------------------------------------------- reminders to customers
@pytest.mark.parametrize("text,lang", [
    ("Rahul ko reminder bhejo", "en-IN"), ("send a reminder to Rahul", "en-IN"),
    ("राहुल को रिमाइंडर भेजो", "hi-IN"), ("રાહુલને રિમાઇન્ડર મોકલો", "gu-IN"),
])
def test_send_reminder_to_a_customer(text, lang):
    d = say(text, lang)
    assert d["intent"] == "send_reminder"
    assert d["extracted_data"]["customer_name"] == "Rahul Sharma" and d["extracted_data"]["balance"] > 0


@pytest.mark.parametrize("text,lang", [("sabko yaad dilao", "en-IN"), ("सबको याद दिलाओ", "hi-IN"), ("બધાને યાદ અપાવો", "gu-IN")])
def test_remind_everyone(text, lang):
    d = say(text, lang)
    assert d["intent"] == "collect_all" and d["extracted_data"]["collect"]["count"] >= 2


def test_remind_me_is_still_a_personal_reminder():
    assert say("Remind me in 10 minutes")["intent"] == "create_reminder"
    assert say("kal 10 baje yaad dilana Rahul ko call")["intent"] == "create_reminder"


def test_reminder_is_logged_on_the_account():
    shop.post("/api/khata/cust_1/reminded")
    acc = next(a for a in shop.get("/api/khata").json()["data"]["accounts"] if a["customer_id"] == "cust_1")
    assert acc["last_reminded_at"]


# ---------------------------------------------------------------- the customer's own khata link
def test_customer_khata_link_is_read_only_and_private():
    links = shop.get("/api/khata/links/all").json()["data"]
    token = links["cust_1"]
    data = anon.get(f"/api/public/khata/{token}").json()["data"]
    assert data["customer"]["name"] == "Rahul Sharma" and data["balance"] > 0
    assert data["shop"]["name"] == "Nandani Textiles" and data["shop"]["upi_id"] == "nandani@okaxis"
    assert all("customer_id" not in e and "id" not in e for e in data["entries"])
    assert anon.get("/api/public/khata/not-a-real-token").status_code == 404
    # only GET exists: nothing can be changed through the link
    assert anon.post(f"/api/public/khata/{token}").status_code == 405


def test_link_is_stable_and_can_be_reset():
    a = shop.post("/api/khata/cust_2/link").json()["data"]["token"]
    assert shop.post("/api/khata/cust_2/link").json()["data"]["token"] == a
    b = shop.post("/api/khata/cust_2/link", params={"reset": True}).json()["data"]["token"]
    assert b != a and anon.get(f"/api/public/khata/{a}").status_code == 404


def test_other_shops_cannot_make_links_for_my_customers():
    assert other.post("/api/khata/cust_1/link").status_code == 404
