# Trade-Selector

An automated B2B sourcing, contact enrichment, deterministic scoring, and client?roduct matching pipeline built with Python, Pandas, DuckDuckGo Search (`ddgs`), and OpenAI-compatible LLM extraction. Designed for cross-border B2B hardware trading workflows, the system separates low-token web discovery from zero-token deterministic ranking and stores all records locally in structured CSV files.

---

## Pipeline Architecture

The workflow runs in four modular stages:

1. **Live Web Discovery & Extraction (`src/ai_sourcer.py`)**
   * Queries live web search results via `ddgs` (with a Bing RSS fallback) at zero LLM token cost.
   * Fetches and strips HTML from top search hits to feed real product specs, certifications, and company profiles into the LLM prompt.
   * Validates every extracted `source_url` via live HTTP reachability checks, deduplicates against existing CSV entries, assigns sequential IDs, and stamps `input_time`.
2. **Zero-Token Contact Enrichment (`enrich_contacts.py`)**
   * Crawls verified supplier and buyer homepages alongside `/contact` and `/contact-us` paths without using LLM tokens.
   * Extracts public email addresses and normalizes regional phone/WhatsApp links into clean E.164 format (`+60`, `+65`, `+852`, `+86`).
3. **Deterministic Standalone Scoring (`src/scorer.py`)**
   * Evaluates and ranks products and buyer leads independently on a `0??00` scale using deterministic rules (0 API tokens).
4. **Pairwise Client?roduct Matching (`src/matcher.py`, `src/score_engine.py`)**
   * Ranks the top-$N$ compatible products for every buyer based on category alignment, budget utilization, order quantity vs. MOQ, destination country, and regulatory certifications.

---

## Project Structure

```text
Trade-Selector/
??? data/
??  ??? products.csv            # Local supplier & product catalog (verified + candidate leads)
??  ??? clients.csv             # Local B2B buyer & contractor leads
??? output/
??  ??? scored_products.csv     # Standalone product viability rankings (0??00)
??  ??? scored_clients.csv      # Standalone buyer lead rankings (0??00)
??  ??? matched_results.csv     # Top-N product recommendations per client
??? src/
??  ??? __init__.py
??  ??? ai_sourcer.py           # Live search, HTML excerpting, URL validation & CSV ingestion
??  ??? matcher.py              # Pairwise client-product ranking engine
??  ??? score_engine.py         # Core pairwise scoring logic
??  ??? scorer.py               # Standalone deterministic product & client scorers
??  ??? test_api.py             # API connectivity smoke test
??? config.json                 # Niche-agnostic search prompts, target regions & cert rules
??? enrich_contacts.py          # Zero-token email & WhatsApp scraper
??? main.py                     # Unified CLI entry point
??? requirements.txt            # Python dependencies
??? README.md
```

---

## Scoring Methodology

### 1. Standalone Product Viability Score (`output/scored_products.csv`)
| Component | Max Points | Evaluation Criteria |
| :--- | :---: | :--- |
| **MOQ Flexibility** | 30 | Lower minimum order quantities (`<= 10` units = `30` pts) favor asset-light trial orders. |
| **Capital Efficiency** | 25 | Lower unit prices (`<= $100` = `25` pts, `<= $200` = `20` pts, `<= $350` = `12` pts). |
| **Stock Depth** | 20 | Ratio of `available_units` to `moq` (`>= 10x` = `20` pts). |
| **Market & Compliance Readiness** | 25 | Coverage of priority hubs (`15` pts) + presence of key certifications (`SIRIM`, `IMDA`, `ST`, `CE`, `FCC`, `RoHS`, up to `10` pts). |

### 2. Standalone Buyer Lead Score (`output/scored_clients.csv`)
| Component | Max Points | Evaluation Criteria |
| :--- | :---: | :--- |
| **Project Budget** | 40 | Scales by `budget_max_usd` (`>= $50,000` = `40` pts, `>= $20,000` = `30` pts). |
| **Order Volume** | 25 | Scales by `order_quantity` (`>= 200` units = `25` pts, `>= 50` = `18` pts, `>= 20` = `12` pts). |
| **Target Market Fit** | 20 | Located in configured `priority_hubs` (`20` pts) or secondary target regions (`12` pts). |
| **Lead Trust & Contactability** | 20 | Reachable domain (`10` pts) + scraped email/WhatsApp (`5` pts) + manual `verified=true` (`5` pts). |

---

## Installation & Setup

### Prerequisites
* Python 3.10 or higher
* An OpenAI-compatible API key (e.g., Alibaba Cloud Model Studio / DashScope)

### Install Dependencies
```powershell
pip install -r requirements.txt
```

### Configure Environment Variables
Set your API credentials in your terminal session before running live web sourcing:

```powershell
$env:DASHSCOPE_API_KEY = "your_api_key_here"
$env:DASHSCOPE_BASE_URL = "[https://dashscope-intl.aliyuncs.com/compatible-mode/v1](https://dashscope-intl.aliyuncs.com/compatible-mode/v1)"
# Optional: override default model (deepseek-v4.1-flash)
$env:DASHSCOPE_MODEL = "deepseek-v4.1-flash"
```

---

## Usage

### 1. Full Pipeline: Source, Enrich Contacts, Score & Match
Discover new product and buyer leads from live web search, scrape public contact details, and generate ranked CSV reports:
```powershell
python main.py --generate-rows 2 --top 3
```

### 2. Offline Re-Scoring & Matching (0 API Tokens)
Re-calculate rankings and matches after manually editing prices, MOQs, or buyer budgets in `data/*.csv`:
```powershell
python main.py --top 3
```

### 3. Contact Enrichment Only (0 API Tokens)
Extract emails and WhatsApp numbers for existing rows in `data/products.csv` and `data/clients.csv`:
```powershell
python main.py --enrich-only --top 3
```

### 4. One-Off Product Niche Override via CLI
Test a different hardware vertical without modifying `config.json` or any `.py` files:
```powershell
python main.py --generate-rows 2 --top 3 `
  --category "Smart Access Control" `
  --product-focus "facial recognition biometric access control terminal smart lock wholesale" `
  --client-focus "security system integrator CCTV access control Sdn Bhd Pte Ltd Malaysia Singapore"
```

---

## Configuration (`config.json`)

Switch default product verticals, target markets, required certifications, and ID prefixes by editing `config.json`:

```json
{
  "category_name": "Commercial EV Chargers",
  "product_focus": "7kW 22kW Type 2 OCPP commercial AC EV charger wallbox wholesale China",
  "client_focus": "EV charging station installer contractor Sdn Bhd Pte Ltd Malaysia Singapore",
  "default_regions": ["Malaysia", "Singapore", "Thailand", "Indonesia"],
  "priority_hubs": ["Malaysia", "Singapore"],
  "default_certifications": ["CE", "RoHS", "SIRIM"],
  "key_certifications": ["SIRIM", "IMDA", "ST", "CE", "FCC", "RoHS"],
  "id_prefix": "HK-B2B-2026",
  "client_id_prefix": "CL-2026"
}
```

---

## Data Verification Workflow

* Newly sourced records are written with `verified=false` to distinguish AI-extracted candidates from confirmed commercial quotes.
* Once a supplier confirms tiered FOB pricing, MOQ, and compliance certificates?r a buyer confirms project volume and budget?pdate the corresponding row in `data/products.csv` or `data/clients.csv`, set `verified` to `true`, and run `python main.py --top 3` to re-rank offline.