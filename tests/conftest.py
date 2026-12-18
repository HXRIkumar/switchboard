from __future__ import annotations

import json
from pathlib import Path

import pytest

from fernhill.commerce.service import CommerceService
from fernhill.helpdesk.service import HelpdeskService

SEED_DIR = Path(__file__).resolve().parents[1] / "data" / "seed"


@pytest.fixture(scope="session")
def archetypes() -> dict[str, list[str]]:
    return json.loads((SEED_DIR / "archetypes.json").read_text())["orders"]


@pytest.fixture
def commerce() -> CommerceService:
    """A fresh in-memory commerce system for each test."""
    return CommerceService()


@pytest.fixture
def helpdesk() -> HelpdeskService:
    return HelpdeskService()


@pytest.fixture
def owner(commerce: CommerceService):
    """The email address an order belongs to."""
    return lambda order_id: commerce.raw_order(order_id)["email"]
