"""API-level tests: full pipeline with the offline stub / scripted fake LLM."""

from finance_coach.domain.schemas import AnomalyExplanation
from finance_coach.llm.base import LLMUnavailableError
from finance_coach.llm.fake_provider import FakeProvider, offline_stub_handler


def test_health(make_client) -> None:
    body = make_client().get("/health").json()
    assert body["status"] == "ok" and body["llm"]["provider"] == "fake"


def test_demo_seed_detects_all_planted_anomalies(make_client) -> None:
    client = make_client()
    result = client.post("/demo/seed").json()
    assert result["inserted"] > 300 and result["categorization"]["by_rule"] > 0

    types = {a["type"] for a in client.get("/anomalies", params={"period": "2026-12"}).json()}
    assert types == {
        "amount_outlier",
        "duplicate_charge",
        "new_merchant_high_amount",
        "subscription_price_change",
        "category_spike",
    }
    # Re-seeding is idempotent.
    again = client.post("/demo/seed").json()
    assert again["inserted"] == 0 and again["duplicates_skipped"] == result["rows_read"]


def test_snapshot_and_review_fallback_in_offline_mode(make_client) -> None:
    client = make_client()
    client.post("/demo/seed")
    snap = client.get("/insights/snapshot", params={"period": "2026-12"}).json()
    ids = {m["id"] for m in snap["metrics"]}
    assert {"total_spend", "savings_rate_pct", "over_budget_shopping"} <= ids
    review = client.post("/coach/review", json={"period": "2026-12"}).json()
    assert review["degraded"] is True and review["generated_by"] == "template" and review["insights"]


def test_user_correction_creates_rule_and_updates_merchant(make_client) -> None:
    client = make_client()
    client.post("/demo/seed")
    review_items = client.get("/transactions", params={"needs_review": True}).json()["items"]
    target = review_items[0]
    res = client.patch(f"/transactions/{target['id']}/category", json={"category": "fees"}).json()
    assert res["rule_created"] and target["id"] in res["updated_transaction_ids"]
    updated = client.get("/transactions", params={"q": target["merchant"]}).json()["items"]
    assert all(t["category"] == "fees" and t["category_source"] == "user" for t in updated)


def test_explain_maps_llm_outage_to_503(make_client) -> None:
    def handler(messages, schema):
        if schema is AnomalyExplanation:
            raise LLMUnavailableError("Ollama is not reachable.")
        return offline_stub_handler(messages, schema)

    client = make_client(FakeProvider(handler))
    client.post("/demo/seed")
    anomaly_id = client.get("/anomalies").json()[0]["id"]
    response = client.post(f"/anomalies/{anomaly_id}/explain")
    assert response.status_code == 503 and response.json()["error"] == "llm_unavailable"
    batch = client.post("/anomalies/explain").json()
    assert batch["explained"] == 0 and batch["degraded_reason"]


def test_invalid_statement_returns_422(make_client) -> None:
    response = make_client().post("/imports", files={"file": ("x.csv", b"a,b\n1,2\n")}, data={"profile": "demo_bank"})
    assert response.status_code == 422 and response.json()["error"] == "invalid_statement"


def test_chat_thread_history(make_client) -> None:
    client = make_client()
    client.post("/demo/seed")
    first = client.post("/coach/chat", json={"question": "How is my dining spend?", "period": "2026-12"}).json()
    client.post("/coach/chat", json={"question": "And shopping?", "thread_id": first["thread_id"]})
    history = client.get(f"/coach/chat/{first['thread_id']}").json()
    assert [t["role"] for t in history["turns"]] == ["user", "assistant", "user", "assistant"]
