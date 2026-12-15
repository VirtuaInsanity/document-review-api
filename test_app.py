from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import DemoProvider, Document, Proposal, app, assess, connect, init_db

client = TestClient(app)


@pytest.mark.parametrize("text,signals", [
    ("TOTAL: 150", []),
    ("TOTAL: 140", ["amount_mismatch"]),
    ("TOTAL: 150\nTOTAL: 150", ["ambiguous_total"]),
])
def test_pipeline(text, signals):
    doc = Document(text=text, expected_cents=150)
    assert assess(doc, DemoProvider())["signals"] == signals


def test_untrusted_provider():
    doc = Document(text="example", expected_cents=1)
    model = Mock()
    model.extract.return_value = Proposal(cents=1, tools=("compare_total", "read_file"))
    assert assess(doc, model) == {"status": "manual", "signals": ["tool_denied"]}
    model.extract.side_effect = TimeoutError()
    assert assess(doc, model)["signals"] == ["provider_timeout"]


def test_invalid_input():
    assert client.post("/reviews", json={"text": " ", "expected_cents": -1}).status_code == 422


def test_postgres_round_trip():
    init_db()
    response = client.post("/reviews", json={"text": "TOTAL: 150", "expected_cents": 150})
    assert response.status_code == 201
    key = response.json()["id"]
    try:
        assert client.get(f"/reviews/{key}").json() == {
            "id": key, "status": "matched", "signals": []
        }
    finally:
        with connect() as db:
            db.execute("DELETE FROM reviews WHERE id=%s", (key,))
