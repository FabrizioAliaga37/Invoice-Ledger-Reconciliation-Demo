# Invoice-to-ledger matching

Process one digital invoice per PDF, check extracted fields and match valid invoices against a ledger CSV. The matching rules run locally. The PDF batch uses the OpenAI Responses API to extract fields. The original CSV demo and all tests run offline.

## Install and test

Use Python 3.11 or newer. From the repository root, create and activate a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux or macOS, use `source .venv/bin/activate` after creating the environment.

```bash
python -m pip install -e . -r requirements-dev.txt
python -m pytest -v
```

For runtime only, use `python -m pip install -e .`. Tests use synthetic PDFs and simulated OpenAI responses. They require no API key. If your environment uses a SOCKS proxy, install its transport support with `python -m pip install "httpx2[socks]>=2.12,<3"` before using the live client.

## Run a PDF batch

Set `OPENAI_API_KEY` in your process environment using a secret manager. For a temporary session in Windows PowerShell you can enter it at a masked prompt.

```powershell
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "OpenAI API key" -AsSecureString)).Password
```

Only process documents you have permission to send to OpenAI. The token count and generation requests include the extracted invoice text, instructions and schema. The ledger stays local. The application uses `store=False`, no application cache and no automatic retries. API use is billable. Keep keys, reports and real invoices out of Git.

```bash
python -m matching_core.cli run --pdf-dir examples/invoices --ledger examples/ledger.csv --out reports/run-01 --token-budget 10000
```

Remove the session key afterwards in PowerShell with `Remove-Item Env:OPENAI_API_KEY`. Use a fresh output directory per run. The command refuses to overwrite reports. Set `--tolerance-days 5` to change the inclusive date window or `--model` to select a compatible Responses model with structured outputs and input token counting.

- Input is a single directory, processed in stable filename order. Only top-level PDFs are read. Multi-page invoices are supported. Each file is one invoice. There is no OCR or invoice splitting.
- The filename identifies the invoice. The model returns vendor, total amount as decimal text, invoice date in YYYY-MM-DD and PO number as text. Unknown fields must be null. Local checks reject incomplete or invalid results before matching. Check source documents when accuracy matters. A valid structure cannot guarantee correct values.
- Use UTF-8 ledger CSV with headers `ledger_id,vendor,po_number,amount,entry_date` and ISO dates. Use plain decimal amounts with a period. For existing invoice CSV loaders use `invoice_id,vendor,po_number,amount,invoice_date`. Both loaders reject non-positive amounts after rounding to cents. An invalid ledger stops the run before extraction.

### Results

`exceptions.csv` contains filename, status and reason code for every unapproved file. Flagged cases include missing fields (`EXTRACTION_INCOMPLETE`), invalid output (`EXTRACTION_INVALID`, `INVALID_AMOUNT`, `INVALID_DATE`), unreadable or empty PDFs, incomplete responses and refusals. Validated invoices receive the matching decisions listed below. Spreadsheet-sensitive filename prefixes are escaped with an apostrophe.

`costs.csv` logs each file, model, token counts, estimated USD cost and reason code. The budget covers model input and output tokens combined. Before each generation, the tool counts the full input and limits generated tokens to the smaller of 512 and the remaining allowance after input. If fewer than 16 output tokens fit, it skips that file and all later files with `BUDGET_EXHAUSTED`. Charged invalid responses count toward the limit. If the API fails or usage cannot be verified, the batch stops making requests and lists remaining files as `RUN_STOPPED`. Blank token or cost cells indicate unknown values. No API request is retried.

Estimates use [GPT-6 Luna standard rates](https://developers.openai.com/api/docs/models/gpt-6-luna) per million tokens. Input costs $0.10, cached reads $0.01, cache writes $0.125 and output $0.50. Estimates exclude account-specific pricing, processing premiums and discounts. Custom models and inputs above 272,000 tokens leave cost blank. Token counting controls the run budget, not the account bill.

Exit code 0 means all files received decisions, including exceptions. Exit code 2 means early stop or invalid configuration. Inspect the console and both reports. A partial run can still contain approved invoices.

### Synthetic examples

At three days, the following outcomes assume accurate extraction. Run `python -m pytest tests/test_examples.py` to check this batch offline.

| File | Expected outcome |
| --- | --- |
| 01.pdf | Approved against LED-01 |
| 02.pdf | Duplicate of the approved first invoice |
| 03.pdf | Amount mismatch |
| 04.pdf | Incomplete extraction because the PO is absent |
| 05.pdf | Date outside the allowed window |

## Run Synthetic Demo Batch (Single Command)

Generates 53 synthetic ledger entries and 60 synthetic invoices (covering exact matches, cent-level rounding, amount mismatches, duplicates, missing POs, unknown POs, date-tolerance boundaries, and ambiguous multi-ledger matches), evaluates every invoice, and prints each decision with its reason code:

```bash
python -m matching_core.cli
```

Optional flag to customize the date tolerance window (default is `±3` days):

```bash
python -m matching_core.cli --tolerance-days 5
```

## Architecture & Rule Pipeline

1. **Normalization & CSV Loaders (`normalization.py`, `loaders.py`)**
   - Trims whitespace and lowercases text.
   - Strips punctuation and trailing legal suffixes (`Inc`, `Corp`, `Corporation`, `Incorporated`, `LLC`, `Ltd`, `Co`, `Company`, `Limited`).
   - Parses currency fields directly into Python `Decimal` rounded to cents (`0.01`) via `ROUND_HALF_UP` (rejecting raw `float` values).

2. **Named Rule Engine (`rules.py`, `engine.py`)**
   Invoices are evaluated sequentially through an ordered tuple of named rules, each mapped to a `ReasonCode` and backed by its own unit test:
   - `duplicate_guard` -> `DUPLICATE_INVOICE` (flags an identical vendor, PO, amount and date tuple only after approval in the current run. Rejected and ambiguous invoices can be evaluated again)
   - `missing_po` -> `MISSING_PO`
   - `po_exists` -> `PO_NOT_FOUND`
   - `vendor_match` -> `VENDOR_MISMATCH`
   - `exact_amount` -> `AMOUNT_MISMATCH`
   - `date_tolerance` -> `DATE_OUT_OF_TOLERANCE`
   - `ambiguous_match` -> `AMBIGUOUS_MATCH` (flags when multiple distinct ledger entries satisfy all exact criteria)
   - `exact_match` -> `EXACT_MATCH`
