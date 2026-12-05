"""Extract emails and WhatsApp/phone numbers from verified CSV URLs (0 LLM tokens)."""

from __future__ import annotations

import csv
import html
import re
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
WA_LINK_RE = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\d{8,15})")
ASEAN_PHONE_RE = re.compile(r"(?:\+?60|\+?65|\+?86|\+?852)[\s().-]*\d[\d\s().-]{6,13}\d")
IGNORE_EMAIL_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")


def _fetch_html(url: str, timeout: float = 6.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(300_000).decode("utf-8", errors="ignore")
        return html.unescape(raw)
    except Exception:
        return ""


def _normalize_e164(raw_phone: str) -> str:
    """Convert scraped ASEAN/HK/CN phone numbers into clean E.164 format for WhatsApp."""
    digits = re.sub(r"\D", "", raw_phone)
    if not digits:
        return ""
    if digits.startswith("600"):
        digits = "60" + digits[3:]
    return f"+{digits}"


def _extract_from_html(page_html: str) -> tuple[set[str], set[str]]:
    emails: set[str] = set()
    phones: set[str] = set()

    for match in EMAIL_RE.findall(page_html):
        clean = match.lower().strip(".")
        if not clean.endswith(IGNORE_EMAIL_EXTS) and "example.com" not in clean:
            emails.add(clean)

    for wa in WA_LINK_RE.findall(page_html):
        normalized = _normalize_e164(wa)
        if 10 <= len(normalized) <= 16:
            phones.add(normalized)

    for ph in ASEAN_PHONE_RE.findall(page_html):
        normalized = _normalize_e164(ph)
        if 10 <= len(normalized) <= 16:
            phones.add(normalized)

    return emails, phones


def enrich_csv_contacts(csv_path: Path) -> None:
    if not csv_path.exists() or csv_path.stat().st_size == 0:
        return

    with csv_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = list(reader.fieldnames or [])
        rows = list(reader)

    if not rows or "source_url" not in headers:
        return

    for col in ("contact_email", "whatsapp_phone"):
        if col not in headers:
            headers.append(col)

    for row in rows:
        base_url = (row.get("source_url") or "").strip()
        if not base_url.startswith(("http://", "https://")):
            continue

        all_emails: set[str] = set()
        all_phones: set[str] = set()

        parsed = urllib.parse.urlparse(base_url)
        root = f"{parsed.scheme}://{parsed.netloc}"
        candidate_pages = [base_url, f"{root}/contact", f"{root}/contact-us"]

        for page_url in dict.fromkeys(candidate_pages):
            page_html = _fetch_html(page_url)
            if page_html:
                e_set, p_set = _extract_from_html(page_html)
                all_emails |= e_set
                all_phones |= p_set
            if all_emails and all_phones:
                break

        if all_emails and not (row.get("contact_email") or "").strip():
            row["contact_email"] = "; ".join(sorted(all_emails)[:3])
        if all_phones and not (row.get("whatsapp_phone") or "").strip():
            row["whatsapp_phone"] = "; ".join(sorted(all_phones)[:3])

        label = row.get("company") or row.get("name") or base_url
        print(
            f"[Enriched] {label} -> "
            f"email={row.get('contact_email') or 'N/A'} | "
            f"phone={row.get('whatsapp_phone') or 'N/A'}"
        )

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    enrich_csv_contacts(base / "data" / "products.csv")
    enrich_csv_contacts(base / "data" / "clients.csv")