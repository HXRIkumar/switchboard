from __future__ import annotations

import json

from fernhill.seed.generate import OUT_DIR, generate


def test_committed_seed_files_match_the_generator():
    """data/seed is generated, never edited by hand. Regenerate with `python -m fernhill.seed.generate`."""
    for name, payload in generate().items():
        assert json.loads((OUT_DIR / f"{name}.json").read_text()) == json.loads(json.dumps(payload)), name


def test_generation_is_deterministic():
    assert json.dumps(generate(), sort_keys=True) == json.dumps(generate(), sort_keys=True)


def test_order_ids_are_unique_and_every_order_has_a_customer():
    data = generate()
    ids = [o["id"] for o in data["orders"]]
    customers = {c["id"] for c in data["customers"]}
    assert len(ids) == len(set(ids))
    assert all(o["customer_id"] in customers for o in data["orders"])


def test_totals_add_up():
    for o in generate()["orders"]:
        expected = o["subtotal"] - o["discount"] + o["shipping_cost"] + o["freight_surcharge"] + o["tax"] + o["duties_collected"]
        assert abs(o["total"] - expected) < 0.011, o["id"]


def test_every_archetype_has_orders():
    archetypes = generate()["archetypes"]["orders"]
    assert len(archetypes) >= 40
    assert all(order_ids for order_ids in archetypes.values())
