"""High-context live web search (ddgs + page text extraction) for B2B CSV sourcing."""

from __future__ import annotations

import csv
import html
import http.client
import io
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

from openai import OpenAI, PermissionDeniedError

DEFAULT_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_CONFIG: dict[str, Any] = {
    "category_name": "Commercial EV Chargers",
    "product_focus": "7kW 22kW Type 2 OCPP commercial AC EV charger wallbox wholesale China",
    "client_focus": "EV charging station installer contractor Sdn Bhd Pte Ltd Malaysia Singapore",
    "default_regions": ["Malaysia", "Singapore", "Thailand", "Indonesia"],
    "priority_hubs": ["Malaysia", "Singapore"],
    "default_certifications": ["CE", "RoHS", "SIRIM"],
    "key_certifications": ["SIRIM", "IMDA", "ST", "CE", "FCC", "RoHS"],
    "id_prefix": "HK-B2B-2026",
    "client_id_prefix": "CL-2026",
}

POSITIVE_DEFAULTS: dict[str, str] = {
    "unit_price_usd": "185.0",
    "budget_min_usd": "3000",
    "budget_max_usd": "40000",
    "moq": "5",
    "available_units": "250",
    "order_quantity": "30",
}

GENERIC_PLACEHOLDERS = {
    "",
    "n/a",
    "na",
    "none",
    "null",
    "unknown",
    "global",
    "worldwide",
    "asia",
    "southeast asia",
    "asean",
    "0",
}


def get_client() -> OpenAI:
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "DASHSCOPE_API_KEY is not set in the current PowerShell session."
        )
    base_url = os.environ.get("DASHSCOPE_BASE_URL", DEFAULT_BASE_URL)
    return OpenAI(api_key=api_key, base_url=base_url, timeout=45.0)


def read_csv_headers(csv_path: Path) -> list[str]:
    if not csv_path.exists() or csv_path.stat().st_size == 0:
        raise FileNotFoundError(
            f"Missing or empty CSV file: {csv_path}. Keep the header row in the file first."
        )
    with csv_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        first_row = next(reader, None) or []
    headers = [col.strip() for col in first_row if col.strip()]
    if not headers:
        raise ValueError(f"No column headers found in {csv_path}.")
    if "input_time" not in headers:
        headers.append("input_time")
    return headers


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _enforce_positive_numerics(row: dict[str, str]) -> dict[str, str]:
    """Guarantee numeric fields required by matcher.py are valid and positive."""
    for col, fallback in POSITIVE_DEFAULTS.items():
        if col in row:
            raw_val = re.sub(r"[^0-9.]", "", row[col])
            try:
                num = float(raw_val) if raw_val else 0.0
            except ValueError:
                num = 0.0
            if num <= 0:
                row[col] = fallback

    if "budget_min_usd" in row and "budget_max_usd" in row:
        b_min = float(row["budget_min_usd"])
        b_max = float(row["budget_max_usd"])
        if b_min > b_max:
            row["budget_min_usd"], row["budget_max_usd"] = str(b_max), str(b_min)
    return row


def _normalize_matcher_fields(
    row: dict[str, str], config: dict[str, Any], apply_category: bool = True
) -> dict[str, str]:
    """Align list columns ('; '-delimited), category names, and single-country region for matcher.py."""
    default_regions = [
        str(r).strip()
        for r in config.get("default_regions", ["Malaysia", "Singapore"])
        if str(r).strip()
    ]
    priority_hubs = [
        str(h).strip()
        for h in config.get("priority_hubs", ["Malaysia", "Singapore"])
        if str(h).strip()
    ]
    default_certs = [
        str(c).strip()
        for c in config.get("default_certifications", ["CE", "RoHS", "SIRIM"])
        if str(c).strip()
    ]
    category_name = str(config.get("category_name", "")).strip()

    default_regions_str = (
        "; ".join(default_regions) if default_regions else "Malaysia; Singapore"
    )
    default_certs_str = (
        "; ".join(default_certs) if default_certs else "CE; RoHS; SIRIM"
    )

    if apply_category and category_name:
        if "category" in row:
            row["category"] = category_name
        if "preferred_categories" in row:
            existing_cats = [
                p.strip()
                for p in re.split(r"[;|,]", row["preferred_categories"])
                if p.strip()
            ]
            if not any(category_name.lower() == c.lower() for c in existing_cats):
                existing_cats.insert(0, category_name)
            row["preferred_categories"] = "; ".join(existing_cats)

    list_defaults = {
        "regions": default_regions_str,
        "certifications": default_certs_str,
        "required_certifications": default_certs_str,
    }
    if "preferred_categories" in row and not row["preferred_categories"].strip():
        row["preferred_categories"] = category_name or "Commercial Hardware"

    for col, default_val in list_defaults.items():
        if col in row:
            val = row[col].strip()
            if val.lower() in GENERIC_PLACEHOLDERS:
                row[col] = default_val
            else:
                parts = [p.strip() for p in re.split(r"[;|,]", val) if p.strip()]
                if col == "regions":
                    filtered = [
                        p for p in parts if p.lower() not in GENERIC_PLACEHOLDERS
                    ]
                    for hub in reversed(priority_hubs):
                        if not any(hub.lower() == x.lower() for x in filtered):
                            filtered.insert(0, hub)
                    parts = filtered
                row[col] = "; ".join(parts) if parts else default_val

    if "preferred_categories" in row:
        parts = [
            p.strip()
            for p in re.split(r"[;|,]", row["preferred_categories"])
            if p.strip()
        ]
        row["preferred_categories"] = "; ".join(parts)

    if "destination_region" in row:
        val = row["destination_region"].strip()
        parts = [p.strip() for p in re.split(r"[;|,]", val) if p.strip()]
        valid = [p for p in parts if p.lower() not in GENERIC_PLACEHOLDERS]
        if valid:
            row["destination_region"] = valid[0]
        else:
            url_lower = row.get("source_url", "").lower()
            if ".sg" in url_lower:
                row["destination_region"] = "Singapore"
            elif ".my" in url_lower:
                row["destination_region"] = "Malaysia"
            else:
                row["destination_region"] = (
                    priority_hubs[0] if priority_hubs else "Malaysia"
                )

    return row


def _clean_row_fields(
    row: dict[str, str], config: dict[str, Any], apply_category: bool = True
) -> dict[str, str]:
    return _normalize_matcher_fields(
        _enforce_positive_numerics(row), config=config, apply_category=apply_category
    )


def _next_sequential_index(
    existing_rows: list[dict[str, str]], headers: list[str]
) -> int:
    """Compute max existing numeric suffix + 1 to prevent duplicate IDs."""
    id_col = (
        "product_id"
        if "product_id" in headers
        else ("client_id" if "client_id" in headers else "")
    )
    if not id_col:
        return len(existing_rows) + 1

    max_num = 0
    for row in existing_rows:
        match = re.search(r"-(\d+)$", row.get(id_col, ""))
        if match:
            max_num = max(max_num, int(match.group(1)))
    return max(max_num, len(existing_rows)) + 1


def _assign_sequential_ids(
    rows: list[dict[str, str]],
    headers: list[str],
    start_index: int,
    config: dict[str, Any],
) -> list[dict[str, str]]:
    prod_prefix = (
        str(config.get("id_prefix", "HK-B2B-2026")).strip() or "HK-B2B-2026"
    )
    client_prefix = (
        str(config.get("client_id_prefix", "CL-2026")).strip() or "CL-2026"
    )
    for offset, row in enumerate(rows):
        seq = start_index + offset
        if "product_id" in headers:
            row["product_id"] = f"{prod_prefix}-{seq:02d}"
        if "client_id" in headers:
            row["client_id"] = f"{client_prefix}-{seq:02d}"
    return rows


def _parse_rows(
    raw_csv: str, headers: list[str], config: dict[str, Any]
) -> list[dict[str, str]]:
    cleaned = _strip_code_fences(raw_csv)
    reader = csv.DictReader(io.StringIO(cleaned))
    parsed: list[dict[str, str]] = []
    ignored_keys = {
        "verified",
        "product_id",
        "client_id",
        "input_time",
        "contact_email",
        "whatsapp_phone",
    }
    for row in reader:
        clean_row = {col: (row.get(col) or "").strip() for col in headers}
        if "verified" in headers and not clean_row.get("verified"):
            clean_row["verified"] = "false"
        if any(v for k, v in clean_row.items() if k not in ignored_keys):
            parsed.append(
                _clean_row_fields(clean_row, config=config, apply_category=True)
            )
    return parsed


def _is_reachable_url(url: str, timeout: float = 5.0) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except urllib.error.HTTPError as exc:
        return exc.code in {401, 403, 405, 429}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return False


def _fetch_page_excerpt(url: str, max_chars: int = 1200, timeout: float = 5.0) -> str:
    """Fetch and strip HTML from a search hit so the LLM can read real specs/profiles."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if not (200 <= resp.status < 400):
                return ""
            raw = resp.read(200_000).decode("utf-8", errors="ignore")
    except Exception:
        return ""

    no_scripts = re.sub(
        r"<(script|style|noscript)[^>]*>.*?</\1>",
        " ",
        raw,
        flags=re.IGNORECASE | re.DOTALL,
    )
    plain = html.unescape(re.sub(r"<[^>]+>", " ", no_scripts))
    compact = re.sub(r"\s+", " ", plain).strip()
    return compact[:max_chars]


def _search_ddgs(query: str, max_results: int = 8) -> list[dict[str, str]]:
    """Fetch live multi-engine web search results via ddgs (0 LLM tokens)."""
    try:
        from ddgs import DDGS
    except ImportError:
        print("[Warning] ddgs not installed. Run: pip install -U ddgs")
        return []

    try:
        raw_hits = DDGS(timeout=10).text(
            query,
            region="wt-wt",
            safesearch="moderate",
            max_results=max_results,
            backend="auto",
        )
    except Exception as exc:
        print(f"[Search Warning] ddgs query failed ({exc}); trying Bing RSS fallback.")
        return []

    results: list[dict[str, str]] = []
    for item in raw_hits or []:
        href = (item.get("href") or "").strip()
        title = (item.get("title") or "").strip()
        body = (item.get("body") or "").strip()
        if href.startswith(("http://", "https://")):
            results.append({"title": title, "url": href, "snippet": body[:240]})
    return results


def _search_bing_rss(
    query: str, max_results: int, timeout: float = 6.0
) -> list[dict[str, str]]:
    """Secondary fallback via Bing RSS feed (0 LLM tokens)."""
    encoded = urllib.parse.urlencode({"q": query, "format": "rss"})
    url = f"[https://www.bing.com/search](https://www.bing.com/search)?{encoded}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []

    results: list[dict[str, str]] = []
    for item in root.findall(".//item"):
        if len(results) >= max_results:
            break
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
        if link.startswith(("http://", "https://")) and _is_reachable_url(link):
            results.append({"title": title, "url": link, "snippet": desc[:240]})
    return results


def _search_web_results(query: str, max_results: int = 8) -> list[dict[str, str]]:
    """Fetch search results and enrich top 4 hits with live page body excerpts."""
    hits = _search_ddgs(query, max_results=max_results)
    if not hits:
        hits = _search_bing_rss(query, max_results=max_results)

    for hit in hits[:4]:
        page_text = _fetch_page_excerpt(hit["url"], max_chars=1200)
        if page_text:
            hit["page_excerpt"] = page_text
    return hits


def _resolve_live_url(entity_name: str, candidate_url: str) -> str:
    """Verify candidate URL or probe likely official domains for a real brand/company."""
    if _is_reachable_url(candidate_url):
        return candidate_url

    if candidate_url.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(candidate_url)
        root_url = f"{parsed.scheme}://{parsed.netloc}/"
        if parsed.netloc and _is_reachable_url(root_url):
            return root_url

    tokens = re.findall(r"[a-zA-Z0-9]+", entity_name.lower())
    if tokens:
        slug = tokens[0]
        for tld in (".com", ".sg", ".com.my", ".com.hk", ".eu"):
            probe = f"https://www.{slug}{tld}/"
            if _is_reachable_url(probe):
                return probe
    return ""


def _query_chat_completions(
    client: OpenAI,
    model: str,
    prompt: str,
    max_tokens: int,
    label: str,
) -> str:
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            extra_body={
                "enable_thinking": False,
                "enable_search": False,
            },
        )
    except PermissionDeniedError as exc:
        raise RuntimeError(
            f"Model '{model}' returned 403 Free Quota Exhausted. "
            "Check remaining free-tier models in Alibaba Cloud Model Studio (Singapore) "
            "and set $env:DASHSCOPE_MODEL = '<available-model>'."
        ) from exc

    if response.usage:
        print(
            f"[Tokens - {label}] prompt={response.usage.prompt_tokens}, "
            f"completion={response.usage.completion_tokens}, "
            f"total={response.usage.total_tokens}"
        )

    content = (response.choices[0].message.content or "").strip()
    if not content:
        raise ValueError(
            "Model returned empty content. Full response dump:\n"
            f"{response.model_dump()}"
        )
    return content


def source_and_store_csv(
    csv_path: Path,
    count: int,
    context_prompt: str,
    append: bool = True,
    model: str | None = None,
    enable_search: bool = True,
    verify_urls: bool = True,
    config: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    if count <= 0:
        raise ValueError("count must be a positive integer.")

    active_cfg = dict(DEFAULT_CONFIG)
    if config:
        active_cfg.update(config)

    headers = read_csv_headers(csv_path)
    client = get_client()
    chosen_model = model or os.environ.get("DASHSCOPE_MODEL", DEFAULT_MODEL)

    existing_rows: list[dict[str, str]] = []
    if append and csv_path.exists() and csv_path.stat().st_size > 0:
        fallback_time = datetime.fromtimestamp(csv_path.stat().st_mtime).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        with csv_path.open("r", newline="", encoding="utf-8-sig") as f:
            for existing in csv.DictReader(f):
                clean_existing = {
                    col: (existing.get(col) or "").strip() for col in headers
                }
                if any(v for k, v in clean_existing.items() if k != "input_time"):
                    if not clean_existing.get("input_time"):
                        clean_existing["input_time"] = fallback_time
                    existing_rows.append(
                        _clean_row_fields(
                            clean_existing, config=active_cfg, apply_category=False
                        )
                    )

    search_hits = (
        _search_web_results(context_prompt, max_results=max(count * 3, 8))
        if enable_search
        else []
    )
    print(f"[Web Search - {csv_path.name}] Retrieved {len(search_hits)} live result(s)")

    web_section = ""
    if search_hits:
        blocks = []
        for idx, h in enumerate(search_hits, start=1):
            block = f"[{idx}] Title: {h['title']}\n    URL: {h['url']}\n    Snippet: {h['snippet']}"
            if h.get("page_excerpt"):
                block += f"\n    Page Text: {h['page_excerpt']}"
            blocks.append(block)
        web_section = (
            "\nLive Web Search Results & Page Excerpts (extract real specs, certifications, and companies from here):\n"
            + "\n".join(blocks)
            + "\n"
        )

    existing_names = [
        r.get("company") or r.get("name") or ""
        for r in existing_rows
        if (r.get("company") or r.get("name"))
    ]
    dedup_rule = (
        f"- Do NOT repeat any of these already-stored entries: {'; '.join(existing_names[-30:])}\n"
        if existing_names
        else ""
    )

    category_name = str(active_cfg.get("category_name", "")).strip()
    category_rule = (
        f"- Use '{category_name}' as the primary category.\n"
        if category_name
        else "- Assign a clear B2B hardware category matching the Focus.\n"
    )
    regions_example = "; ".join(
        active_cfg.get("default_regions", ["Malaysia", "Singapore"])[:3]
    )
    certs_example = "; ".join(
        active_cfg.get("default_certifications", ["CE", "RoHS", "SIRIM"])
    )
    first_hub = (active_cfg.get("priority_hubs") or ["Malaysia"])[0]

    excluded_cols = {
        "verified",
        "product_id",
        "client_id",
        "input_time",
        "contact_email",
        "whatsapp_phone",
    }
    llm_headers = [h for h in headers if h not in excluded_cols]
    prompt = (
        f"Extract {count} real, distinct B2B records as CSV from the Live Web Search Results below.\n"
        f"Headers: {','.join(llm_headers)}\n"
        f"Focus: {context_prompt}\n"
        "Rules:\n"
        "- Extract actual model numbers, certifications, prices, MOQs, and company names directly from the Page Text and Snippets.\n"
        "- Exclude upstream OEM manufacturers when generating B2B buyers/clients.\n"
        f"{dedup_rule}"
        "- NEVER put commas inside cell values; separate lists with semicolons.\n"
        f"{category_rule}"
        f"- For product 'regions', list specific countries separated by semicolons (e.g., \"{regions_example}\").\n"
        f"- For client 'destination_region', put ONE country only (e.g., \"{first_hub}\").\n"
        f"- For certifications, list applicable standards separated by semicolons (e.g., \"{certs_example}\").\n"
        "- Put the exact source URL in source_url and page title in source_title.\n"
        "- All numeric fields MUST be realistic positive numbers (greater than 0).\n"
        "- Output CSV only (no markdown fences).\n"
        f"{web_section}"
    )

    content = _query_chat_completions(
        client=client,
        model=chosen_model,
        prompt=prompt,
        max_tokens=min(600 + count * 180, 1800),
        label=csv_path.name,
    )
    rows = _parse_rows(content, headers, config=active_cfg)

    if verify_urls and "source_url" in headers:
        verified_rows: list[dict[str, str]] = []
        for row in rows:
            entity = row.get("company") or row.get("name") or ""
            raw_url = row.get("source_url", "")
            live_url = _resolve_live_url(entity, raw_url)
            if live_url:
                if live_url != raw_url:
                    print(f"[Normalized URL] {entity}: {raw_url} -> {live_url}")
                row["source_url"] = live_url
                verified_rows.append(row)
            else:
                print(f"[Skipped unreachable URL] {entity}: {raw_url}")
        rows = verified_rows

    if not rows:
        raise ValueError(
            f"No valid rows with reachable URLs parsed for {csv_path.name}. Raw output:\n{content}"
        )

    start_idx = _next_sequential_index(existing_rows, headers)
    rows = _assign_sequential_ids(rows, headers, start_index=start_idx, config=active_cfg)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for row in rows:
        row["input_time"] = now_str

    all_rows = existing_rows + rows

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows)

    return rows