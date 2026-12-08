"""Keep the documents honest: they must match the real database and the cost model."""

import re
from pathlib import Path

from sqlalchemy import text

from tools.cost_model import to_markdown

DOCS = Path(__file__).resolve().parents[1] / "docs"


def test_er_diagram_lists_every_real_table_and_column(admin_engine):
    diagram = (DOCS / "er_diagram.md").read_text(encoding="utf-8")
    drawn: dict[str, set[str]] = {}
    for table, body in re.findall(r"^\s{4}(\w+) \{\n(.*?)^\s{4}\}", diagram, flags=re.S | re.M):
        drawn[table] = {line.split()[1] for line in body.strip().splitlines()}
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
            )
        ).all()
    real: dict[str, set[str]] = {}
    for table, column in rows:
        real.setdefault(table, set()).add(column)
    assert drawn == real


def test_cost_document_matches_the_cost_model():
    doc = (DOCS / "cost_per_business.md").read_text(encoding="utf-8")
    tables = doc.split("<!-- cost-tables:start -->")[1].split("<!-- cost-tables:end -->")[0].strip()
    assert tables == to_markdown().strip(), "run: python -m tools.cost_model --write"


def test_there_are_five_adrs_with_the_required_parts():
    adrs = sorted((DOCS / "adr").glob("000*.md"))
    assert len(adrs) >= 5
    for adr in adrs:
        content = adr.read_text(encoding="utf-8")
        for part in ("## Context", "## Options", "## Decision", "## Consequences"):
            assert part in content, f"{adr.name} is missing {part}"
