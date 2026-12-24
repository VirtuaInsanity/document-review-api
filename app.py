import os
import re
from typing import Annotated, Protocol
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="Document review")


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=8000)
    expected_cents: int = Field(strict=True, gt=0, le=10**12)


class Proposal(BaseModel):
    cents: int | None
    tools: tuple[str, ...]


class Provider(Protocol):
    def extract(self, text: str) -> Proposal: ...


class DemoProvider:
    def extract(self, text: str) -> Proposal:
        totals = re.findall(r"^TOTAL: ([0-9]{1,13})\r?$", text, re.MULTILINE)
        value = int(totals[0]) if len(totals) == 1 else None
        return Proposal(cents=value, tools=("compare_total",))


def provider() -> Provider:
    return DemoProvider()


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"])


def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            id uuid PRIMARY KEY, result jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")


def assess(doc: Document, model: Provider) -> dict:
    try:
        proposal = model.extract(doc.text)
    except TimeoutError:
        return {"status": "manual", "signals": ["provider_timeout"]}
    signals = []
    # Не исполняем произвольные команды модели, даже если в тексте есть инструкции.
    if proposal.tools != ("compare_total",):
        signals.append("tool_denied")
    elif proposal.cents is None:
        signals.append("ambiguous_total")
    elif proposal.cents != doc.expected_cents:
        signals.append("amount_mismatch")
    return {"status": "manual" if signals else "matched", "signals": signals}


@app.post("/reviews", status_code=201)
def review(doc: Document, model: Annotated[Provider, Depends(provider)]):
    result = assess(doc, model)
    key = uuid4()
    with connect() as db:
        db.execute("INSERT INTO reviews(id, result) VALUES (%s, %s)", (key, Jsonb(result)))
    return {"id": key, **result}


@app.get("/reviews/{key}")
def lookup(key: UUID):
    with connect() as db:
        row = db.execute("SELECT result FROM reviews WHERE id=%s", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "Review not found")
    return {"id": key, **row[0]}


if __name__ == "__main__":
    init_db()
