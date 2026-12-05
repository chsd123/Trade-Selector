"""Load local CSV records and rank products for each client."""

from pathlib import Path
from typing import Iterable, List

import pandas as pd

from .score_engine import score_product


PRODUCT_COLUMNS = {
    "product_id",
    "name",
    "category",
    "unit_price_usd",
    "moq",
    "available_units",
    "regions",
    "certifications",
}
CLIENT_COLUMNS = {
    "client_id",
    "company",
    "preferred_categories",
    "budget_min_usd",
    "budget_max_usd",
    "order_quantity",
    "destination_region",
    "required_certifications",
}
RESULT_COLUMNS = [
    "client_id",
    "company",
    "product_id",
    "product_name",
    "total_score",
    "category_score",
    "budget_score",
    "quantity_score",
    "region_score",
    "certification_score",
    "estimated_order_cost_usd",
]


def _read_csv(path: Path, required_columns: Iterable[str]) -> pd.DataFrame:
    frame = pd.read_csv(path)
    missing = sorted(set(required_columns) - set(frame.columns))
    if missing:
        raise ValueError(
            "{} is missing required columns: {}".format(path, ", ".join(missing))
        )
    if frame.empty:
        raise ValueError("{} contains no records".format(path))
    return frame


def _split_values(value: str) -> List[str]:
    return [part.strip() for part in str(value).split(";") if part.strip()]


def _records(frame: pd.DataFrame, list_columns: Iterable[str]) -> List[dict]:
    records = frame.to_dict(orient="records")
    for record in records:
        for column in list_columns:
            record[column] = _split_values(record[column])
    return records


def match_products(
    products_path: Path, clients_path: Path, top_n: int = 3
) -> pd.DataFrame:
    """Return the top-scoring products for each client using only local CSVs."""
    if top_n < 1:
        raise ValueError("top_n must be at least 1")

    products_frame = _read_csv(products_path, PRODUCT_COLUMNS)
    clients_frame = _read_csv(clients_path, CLIENT_COLUMNS)
    products = _records(products_frame, ("regions", "certifications"))
    clients = _records(
        clients_frame, ("preferred_categories", "required_certifications")
    )

    results = []
    for client in clients:
        if float(client["budget_min_usd"]) > float(client["budget_max_usd"]):
            raise ValueError(
                "Client {} has a minimum budget above its maximum".format(
                    client["client_id"]
                )
            )
        if int(client["order_quantity"]) <= 0:
            raise ValueError(
                "Client {} must have a positive order quantity".format(
                    client["client_id"]
                )
            )

        client_results = []
        for product in products:
            if int(product["moq"]) <= 0 or int(product["available_units"]) <= 0:
                raise ValueError(
                    "Product {} must have positive MOQ and available units".format(
                        product["product_id"]
                    )
                )
            scores = score_product(product, client)
            client_results.append(
                {
                    "client_id": client["client_id"],
                    "company": client["company"],
                    "product_id": product["product_id"],
                    "product_name": product["name"],
                    "estimated_order_cost_usd": round(
                        float(product["unit_price_usd"])
                        * int(client["order_quantity"]),
                        2,
                    ),
                    **scores
                }
            )

        ranked = pd.DataFrame(client_results).sort_values(
            ["total_score", "estimated_order_cost_usd", "product_id"],
            ascending=[False, True, True],
            kind="mergesort",
        )
        results.append(ranked.head(top_n))

    return pd.concat(results, ignore_index=True)[RESULT_COLUMNS]
