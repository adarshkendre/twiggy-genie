from sqlalchemy.exc import OperationalError


def test_guest_database_outage_returns_safe_json(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise OperationalError("hidden sql", {}, RuntimeError("private database credentials"))

    monkeypatch.setattr("app.auth.create", unavailable)
    response = client.post(
        "/api/eval/token", json={"diet": "veg", "city": "Pune", "allergens": []}
    )
    assert response.status_code == 503
    assert "database" in response.json()["detail"]
    assert "private" not in response.text and "hidden" not in response.text
