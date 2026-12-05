"""Command-line entry point for configurable B2B sourcing, enrichment, scoring, and matching."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from enrich_contacts import enrich_csv_contacts
from src.ai_sourcer import DEFAULT_CONFIG, source_and_store_csv
from src.matcher import match_products
from src.scorer import score_clients, score_products


def load_config(config_path: Path) -> dict[str, Any]:
    """Load config.json if present, falling back to built-in defaults."""
    merged = dict(DEFAULT_CONFIG)
    if config_path.exists() and config_path.stat().st_size > 0:
        with config_path.open("r", encoding="utf-8-sig") as f:
            user_cfg = json.load(f)
        if isinstance(user_cfg, dict):
            merged.update(user_cfg)
    return merged


def main() -> int:
    project_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Source, enrich, score, and rank local B2B product and client CSV records."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=project_dir / "config.json",
        help="Path to config.json (default: ./config.json).",
    )
    parser.add_argument(
        "--products",
        type=Path,
        default=project_dir / "data" / "products.csv",
        help="Path to the local products CSV.",
    )
    parser.add_argument(
        "--clients",
        type=Path,
        default=project_dir / "data" / "clients.csv",
        help="Path to the local clients CSV.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=3,
        help="Number of product matches to show for each client.",
    )
    parser.add_argument(
        "--generate-rows",
        type=int,
        default=0,
        metavar="N",
        help=(
            "Source N candidate product rows into --products and N candidate client rows "
            "into --clients before enriching, scoring, and matching."
        ),
    )
    parser.add_argument(
        "--overwrite-sourced",
        action="store_true",
        help="Replace existing rows in --products and --clients instead of appending.",
    )
    parser.add_argument(
        "--enrich-only",
        action="store_true",
        help="Run contact email/WhatsApp extraction on existing CSVs without sourcing new rows.",
    )
    parser.add_argument(
        "--category",
        type=str,
        default=None,
        help="Override category_name from config.json for this run.",
    )
    parser.add_argument(
        "--product-focus",
        type=str,
        default=None,
        help="Override product_focus search keywords from config.json.",
    )
    parser.add_argument(
        "--client-focus",
        type=str,
        default=None,
        help="Override client_focus search keywords from config.json.",
    )
    args = parser.parse_args()

    if args.generate_rows < 0:
        parser.error("--generate-rows must be 0 or a positive integer.")

    config = load_config(args.config)
    if args.category is not None:
        config["category_name"] = args.category.strip()
    product_focus = args.product_focus or config["product_focus"]
    client_focus = args.client_focus or config["client_focus"]

    if args.generate_rows > 0:
        prod_rows = source_and_store_csv(
            csv_path=args.products,
            count=args.generate_rows,
            context_prompt=product_focus,
            append=not args.overwrite_sourced,
            config=config,
        )
        client_rows = source_and_store_csv(
            csv_path=args.clients,
            count=args.generate_rows,
            context_prompt=client_focus,
            append=not args.overwrite_sourced,
            config=config,
        )
        print(
            f"Saved {len(prod_rows)} product row(s) to {args.products} and "
            f"{len(client_rows)} client row(s) to {args.clients}."
        )
        enrich_csv_contacts(args.products)
        enrich_csv_contacts(args.clients)
    elif args.enrich_only:
        enrich_csv_contacts(args.products)
        enrich_csv_contacts(args.clients)

    output_dir = project_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Standalone deterministic scoring (0 tokens)
    scored_products = score_products(args.products, config=config)
    scored_clients = score_clients(args.clients, config=config)
    scored_products_path = output_dir / "scored_products.csv"
    scored_clients_path = output_dir / "scored_clients.csv"
    scored_products.to_csv(scored_products_path, index=False, encoding="utf-8-sig")
    scored_clients.to_csv(scored_clients_path, index=False, encoding="utf-8-sig")

    # 2. Pairwise deterministic matching (0 tokens)
    matches = match_products(args.products, args.clients, args.top)
    matched_path = output_dir / "matched_results.csv"
    matches.to_csv(matched_path, index=False, encoding="utf-8-sig")

    print("\n=== TOP SCORED PRODUCTS ===")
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

    print("\n=== TOP CLIENT-PRODUCT MATCHES ===")
    print(matches.to_string(index=False))
    print(
        f"\nSaved outputs to:\n"
        f"- {matched_path}\n"
        f"- {scored_products_path}\n"
        f"- {scored_clients_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())