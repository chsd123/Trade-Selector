"""Deterministic standalone scoring for B2B products and clients (0 API tokens)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import pandas as pd

FALLBACK_HUBS = {"malaysia", "singapore"}
FALLBACK_REGIONS = {
    "malaysia",
    "singapore",
    "indonesia",
    "thailand",
    "vietnam",
    "philippines",
}
FALLBACK_CERTS = {"sirim", "imda", "st", "ce", "fcc", "rohs"}


def _load_scoring_sets(
    config: dict[str, Any] | None = None,
) -> tuple[set[str], set[str], set[str]]:
    cfg = dict(config or {})
    if not cfg:
        cfg_path = Path(__file__).resolve().parent.parent / "config.json"
        if cfg_path.exists() and cfg_path.stat().st_size > 0:
            with cfg_path.open("r", encoding="utf-8-sig") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg = loaded

    hubs = {
        str(x).strip().lower() for x in cfg.get("priority_hubs", []) if str(x).strip()
    } or FALLBACK_HUBS
    regions = {
        str(x).strip().lower() for x in cfg.get("default_regions", []) if str(x).strip()
    } or FALLBACK_REGIONS
    regions |= hubs
    certs = {
        str(x).strip().lower()
        for x in cfg.get("key_certifications", [])
        if str(x).strip()
    } or FALLBACK_CERTS
    return hubs, regions, certs


def _num_series(
    df: pd.DataFrame, candidates: list[str], default: float = 0.0
) -> pd.Series:
    for col in candidates:
        if col in df.columns:
            return pd.to_numeric(df[col], errors="coerce").fillna(default)
    return pd.Series(default, index=df.index, dtype="float64")


def _str_series(df: pd.DataFrame, candidates: list[str]) -> pd.Series:
    for col in candidates:
        if col in df.columns:
            return df[col].fillna("").astype(str)
    return pd.Series("", index=df.index, dtype="object")


def score_products(
    products_path: Path, config: dict[str, Any] | None = None
) -> pd.DataFrame:
    """Rank products (0-100) for asset-light B2B export viability."""
    df = pd.read_csv(products_path, encoding="utf-8-sig")
    if df.empty:
        return df

    if "input_time" not in df.columns:
        df["input_time"] = ""

    priority_hubs, target_regions, key_certs = _load_scoring_sets(config)

    price = _num_series(df, ["unit_price_usd"])
    moq = _num_series(df, ["moq"], default=1.0)
    stock = _num_series(df, ["available_units"])
    regions_text = _str_series(df, ["regions", "region"]).str.lower()
    certs_text = _str_series(df, ["certifications", "certification"]).str.lower()

    moq_score = moq.apply(
        lambda x: 30.0 if x <= 10 else (22.0 if x <= 30 else (14.0 if x <= 100 else 6.0))
    )
    price_score = price.apply(
        lambda x: 25.0 if 0 < x <= 100 else (20.0 if x <= 200 else (12.0 if x <= 350 else 5.0))
    )
    stock_ratio = stock / moq.replace(0, 1)
    stock_score = stock_ratio.apply(
        lambda r: 20.0 if r >= 10 else (14.0 if r >= 3 else (8.0 if r >= 1 else 0.0))
    )

    def _readiness(idx: int) -> float:
        r_txt = regions_text.iloc[idx]
        c_txt = certs_text.iloc[idx]
        reg_pts = (
            15.0
            if any(h in r_txt for h in priority_hubs)
            else (10.0 if any(c in r_txt for c in target_regions) else 4.0)
        )
        cert_hits = sum(1 for cert in key_certs if cert in c_txt)
        cert_pts = min(cert_hits * 3.5, 10.0)
        return round(reg_pts + cert_pts, 2)

    readiness_score = pd.Series([_readiness(i) for i in range(len(df))], index=df.index)

    df["moq_score"] = moq_score
    df["price_score"] = price_score
    df["stock_score"] = stock_score
    df["readiness_score"] = readiness_score
    df["product_score"] = (
        df["moq_score"] + df["price_score"] + df["stock_score"] + df["readiness_score"]
    ).round(2)

    return df.sort_values(by="product_score", ascending=False).reset_index(drop=True)


def score_clients(
    clients_path: Path, config: dict[str, Any] | None = None
) -> pd.DataFrame:
    """Rank B2B buyer leads (0-100) by deal size, volume, market fit, and contactability."""
    df = pd.read_csv(clients_path, encoding="utf-8-sig")
    if df.empty:
        return df

    if "input_time" not in df.columns:
        df["input_time"] = ""

    priority_hubs, target_regions, _ = _load_scoring_sets(config)

    budget = _num_series(df, ["budget_max_usd", "budget"])
    qty = _num_series(df, ["order_quantity"])
    regions_text = _str_series(df, ["destination_region", "regions", "region"]).str.lower()
    urls = _str_series(df, ["source_url"])
    emails = _str_series(df, ["contact_email"])
    phones = _str_series(df, ["whatsapp_phone"])
    verified = _str_series(df, ["verified"]).str.lower()

    budget_score = budget.apply(
        lambda b: 40.0 if b >= 50000 else (30.0 if b >= 20000 else (20.0 if b >= 5000 else 10.0))
    )
    qty_score = qty.apply(
        lambda q: 25.0 if q >= 200 else (18.0 if q >= 50 else (12.0 if q >= 20 else 6.0))
    )
    region_score = regions_text.apply(
        lambda r: (
            20.0
            if any(h in r for h in priority_hubs)
            else (12.0 if any(c in r for c in target_regions) else 5.0)
        )
    )

    url_pts = urls.apply(
        lambda u: 10.0 if u.startswith(("http://", "https://")) else 0.0
    )
    contact_pts = (emails.str.contains("@") | (phones.str.len() >= 8)).apply(
        lambda has_contact: 5.0 if has_contact else 0.0
    )
    ver_pts = verified.apply(lambda v: 5.0 if v == "true" else 0.0)
    trust_score = (url_pts + contact_pts + ver_pts).clip(upper=20.0)

    df["budget_score"] = budget_score
    df["volume_score"] = qty_score
    df["market_score"] = region_score
    df["trust_score"] = trust_score
    df["client_score"] = (
        df["budget_score"] + df["volume_score"] + df["market_score"] + df["trust_score"]
    ).round(2)

    return df.sort_values(by="client_score", ascending=False).reset_index(drop=True)


def main() -> int:
    project_dir = Path(__file__).resolve().parent.parent
    products_csv = project_dir / "data" / "products.csv"
    clients_csv = project_dir / "data" / "clients.csv"
    output_dir = project_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    scored_products = score_products(products_csv)
    scored_clients = score_clients(clients_csv)

    prod_out = output_dir / "scored_products.csv"
    client_out = output_dir / "scored_clients.csv"
    scored_products.to_csv(prod_out, index=False, encoding="utf-8-sig")
    scored_clients.to_csv(client_out, index=False, encoding="utf-8-sig")

    print("=== TOP SCORED PRODUCTS ===")
    prod_cols = [
        c
        for c in [
            "product_id",
            "name",
            "unit_price_usd",
            "moq",
            "product_score",
            "contact_email",
            "input_time",
        ]
        if c in scored_products.columns
    ]
    print(scored_products[prod_cols].to_string(index=False))

    print("\n=== TOP SCORED CLIENTS ===")
    client_cols = [
        c
        for c in [
            "client_id",
            "company",
            "order_quantity",
            "budget_max_usd",
            "client_score",
            "contact_email",
            "whatsapp_phone",
            "input_time",
        ]
        if c in scored_clients.columns
    ]
    print(scored_clients[client_cols].to_string(index=False))
    print(f"\nSaved to {prod_out} and {client_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())