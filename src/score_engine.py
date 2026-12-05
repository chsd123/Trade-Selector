"""Deterministic scoring rules for local product and client records."""

from typing import Dict, Iterable


WEIGHTS = {
    "category": 40.0,
    "budget": 25.0,
    "quantity": 20.0,
    "region": 10.0,
    "certifications": 5.0,
}


def category_score(product_category: str, preferred_categories: Iterable[str]) -> float:
    """Return the category points when a product is in the client's preferences."""
    return WEIGHTS["category"] if product_category in preferred_categories else 0.0


def budget_score(
    order_cost: float, budget_min: float, budget_max: float
) -> float:
    """Score order cost against the client's inclusive total-order budget."""
    if budget_min <= order_cost <= budget_max:
        return WEIGHTS["budget"]

    boundary = budget_min if order_cost < budget_min else budget_max
    gap_ratio = abs(order_cost - boundary) / max(abs(boundary), 1.0)
    return WEIGHTS["budget"] * max(0.0, 1.0 - gap_ratio)


def quantity_score(order_quantity: int, moq: int, available_units: int) -> float:
    """Score whether the requested quantity satisfies MOQ and stock limits."""
    if moq <= order_quantity <= available_units:
        return WEIGHTS["quantity"]

    if order_quantity < moq:
        fit_ratio = order_quantity / moq
    else:
        fit_ratio = available_units / order_quantity
    return WEIGHTS["quantity"] * max(0.0, min(1.0, fit_ratio))


def region_score(product_regions: Iterable[str], destination_region: str) -> float:
    """Return the region points when the product is sold in the destination."""
    return (
        WEIGHTS["region"]
        if destination_region in product_regions
        else 0.0
    )


def certification_score(
    product_certifications: Iterable[str],
    required_certifications: Iterable[str],
) -> float:
    """Return certification points when every client requirement is covered."""
    return (
        WEIGHTS["certifications"]
        if set(required_certifications).issubset(set(product_certifications))
        else 0.0
    )


def score_product(product: Dict, client: Dict) -> Dict[str, float]:
    """Calculate all score components and the total for one product-client pair."""
    order_cost = float(product["unit_price_usd"]) * int(client["order_quantity"])
    scores = {
        "category_score": category_score(
            product["category"], client["preferred_categories"]
        ),
        "budget_score": budget_score(
            order_cost,
            float(client["budget_min_usd"]),
            float(client["budget_max_usd"]),
        ),
        "quantity_score": quantity_score(
            int(client["order_quantity"]),
            int(product["moq"]),
            int(product["available_units"]),
        ),
        "region_score": region_score(
            product["regions"], client["destination_region"]
        ),
        "certification_score": certification_score(
            product["certifications"], client["required_certifications"]
        ),
    }
    scores["total_score"] = sum(scores.values())
    return scores
