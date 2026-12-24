from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import DemoProvider, Document, Proposal, app, assess, connect, init_db

client = TestClient(app)


@pytest.mark.parametrize("text,signals", [
    ("TOTAL: 150", []),
    ("TOTAL: 140", ["amount_mismatch"]),
    ("TOTAL: 150\nTOTAL: 150", ["ambiguous_total"]),
    ("Invoice\r\nTOTAL: 150\r\nFooter", []),
    ("TOTAL: 150\r\nTOTAL: 150\r\nFooter", ["ambiguous_total"]),
    ("Invoice\r\nTOTAL: 140\r\nFooter", ["amount_mismatch"]),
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


@pytest.mark.parametrize("text", ["TOTAL: 150", "Invoice\r\nTOTAL: 150\r\nFooter"])
def test_postgres_round_trip(text):
    init_db()
    response = client.post("/reviews", json={"text": text, "expected_cents": 150})
    assert response.status_code == 201
    key = response.json()["id"]
    try:
        assert client.get(f"/reviews/{key}").json() == {
            "id": key, "status": "matched", "signals": []
        }
    finally:
        with connect() as db:
            db.execute("DELETE FROM reviews WHERE id=%s", (key,))
