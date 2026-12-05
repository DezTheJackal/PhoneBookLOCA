# 📱 PhoneBookLOCA v2.4.0

<div align="center">

<img src="assets/logo.svg" alt="PhoneBookLOCA" width="600">

**Phone Number OSINT & Geolocation Intelligence Platform**

[![Python Version](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/status-active-success.svg)]()
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-brightgreen.svg)]()

*For educational, authorized security research, and law enforcement use only*

[Features](#-features) • [Installation](#-installation) • [Usage](#-usage) • [What's New](#-whats-new-in-v240) • [Legal Evidence Module](#-legal-evidence-module-pbl_legalpy)

</div>

-----

## 🎯 What is PhoneBookLOCA?

PhoneBookLOCA is a phone-number OSINT and geolocation-intelligence CLI. It resolves a number to carrier,
line type, and an approximate area-code-level location; layers on porting-likelihood scoring, historical
tracking, batch pattern analysis, and passive OSINT lead generation; and produces exportable reports for
investigative use. Everything is built on **public data** (libphonenumber, an optional free OpenCellID
key, and public web lookups) — it does not access carrier networks or provide real GPS tracking.

### Evolution Timeline

| Version | Key Features | Developer |
|---------|---------------|-----------|
| **v1.0** | Basic phone lookup, validation, carrier info | **DezTheJackal** |
| **v1.1** | OSINT web scanner (Go), API integration | 0xb0rn3 \| oxbv1 |
| **v2.0** | SQLite caching, batch analysis foundation | 0xb0rn3 \| oxbv1 |
| **v2.1** | Enhanced geolocation, LE case tracking | **DezTheJackal** |
| **v2.2** | Worldwide area-code database, porting detection | **DezTheJackal** |
| **v2.3** | Confidence/risk scoring, OSINT command wired to the Go scraper, CSV/HTML export, cross-platform (Windows/macOS), bug fixes | **DezTheJackal** |
| **v2.3.1** | OSINT upgrade: corrected lookup links, messaging-app checks, data-breach check with its own report files | **DezTheJackal** |
| **v2.4.0** | Free AI briefings (Gemini/Groq), `setup_apis.py` key wizard, OpenCellID call fixed, free-only API policy | **DezTheJackal** |

-----

## ✨ What's New in v2.4.0

**Free-only APIs.** Every API PhoneBookLOCA integrates with is free, and `setup_apis.py` only offers free
services.

- **`setup_apis.py` — setup wizard.** Shows the exact link and the steps to copy each free key *before*
  asking for it, optionally opens the page in your browser, takes the key hidden, verifies it live, picks a
  working model automatically and saves it. Also `--links`, `--status`, `--reset`, `--only`.
- **AI briefings** (`--ai`, interactive `ai <number>`, and a case briefing after `--le-mode --batch FILE --ai`).
  `--ai` implies `--geo --osint`. Uses Gemini or Groq (whichever you configured; the other is an automatic
  fallback). **Privacy by design:** the phone number, case number, officer, agency and breach-file names are
  never sent — only non-identifying metadata (carrier, line type, country, porting/geolocation scores, breach
  *counts* and exposed field *names*). Each briefing is saved to `~/.phonebookloca/reports/ai/` together with
  the exact data that was sent. Google's free tier may use submitted data to improve its products, which is
  why nothing identifying is ever included.
- **Fix: OpenCellID.** The old tower lookup sent parameters OpenCellID does not accept; it now uses the
  documented `BBOX` form (and requests at most 5 cells to save your free credits). API keys are scrubbed from
  verbose error messages. Note OpenCellID only serves this lookup to whitelisted keys.
- **Config file.** Keys saved by the wizard are loaded automatically; real environment variables win.
- **Paid breach APIs are no longer advertised** (HIBP/LeakCheck need paid keys); the offline breach-file
  check and the free manual links remain.

### Earlier: v2.3.1

Only the OSINT section changed — every command and flag works exactly as before (`--osint`, the
`osint <number>` command, and `--le-mode` all pick up the new behavior automatically).

- **More accurate links** — Truecaller now uses the ISO region (`/search/za/...`) instead of the calling
  code, Whitepages uses its dashed US format (and only appears for `+1` numbers), and dorks search the
  number in E.164, international *and* local formats at once. Each dork also gets a clickable Google link.
- **Messaging-app checks** — direct `wa.me`, `t.me` and `signal.me` links for the number.
- **Data-breach check — works with no API at all.** It runs inside OSINT and searches breach files you
  already hold, offline, in `~/.phonebookloca/breach_data/` (see below). Free manual links —
  [Have I Been Pwned](https://haveibeenpwned.com/) and
  [Max Intel Phone Lookup](https://maxintel.org/phone.html) — are always shown, along with the
  open-source tools [PhoneInfoga](https://github.com/sundowndev/phoneinfoga) and
  [Ignorant](https://github.com/megadose/ignorant) for deeper local recon. No paid platform is linked.
- **Own output files** — if a breach is found (offline or online), `BREACH_<number>_<timestamp>.json` and
  `.html` are written to `~/.phonebookloca/reports/breach/`. Nothing is written when no breach is found.
  Only the source/file name, line number, date and the *names* of exposed fields are saved — never leaked
  passwords or other raw values.
- **Fix:** a cached plain lookup no longer hides `--geo` / `--osint` sections requested afterwards, and
  OSINT/breach results are always fetched live rather than served from cache.

### LE mode over a list of numbers

```bash
./PhoneBookLOCA --le-mode --batch numbers.txt
```

It also works inside interactive mode: `PhoneBook> le-mode --batch numbers.txt`.

**You only need the file name.** `--batch` (with or without `--le-mode`) and the interactive `batch` /
`le-mode --batch` commands look for the file in: the current folder, the tool's folder, your home folder,
`~/Documents`, `~/Desktop`, `~/Downloads` and `~/.phonebookloca` (first match wins, not recursive). The
extension is optional (`numbers` finds `numbers.txt`). The tool prints `Using <path>` when it found the file
somewhere other than the path you typed, and warns if the same name exists in several folders. Full paths and
`~/paths` still work exactly as before.

`numbers.txt` has one number per line in international format (`+27821234567`). Blank lines, `#` comments
and duplicates are ignored; Windows line endings are fine. You answer the case questions **once** (case
number, officer, agency, case type, priority, export format); then every number is run with geolocation,
porting analysis, OSINT **and the breach check**.

- Each number becomes its own case: `<Case Number>-001`, `-002`, … (case numbers must be unique).
- Per number: the usual LE report set (JSON/CSV/HTML per your export choice) plus breach report files for
  any number found in your breach data.
- At the end: a summary table on screen and `LE_Summary_<case>_<timestamp>.csv/.html/.json` in
  `~/.phonebookloca/reports/` — one row per number with status, carrier, location, line type, porting
  likelihood, breach result and the report files created.
- An invalid number or an error on one number is recorded in the summary and the run continues; Ctrl+C
  stops early but still writes the summary for the numbers already done.

### Offline breach check (no API needed)

Put breach/leak datasets you are authorised to hold into the breach folder — it is created automatically on
the first `--osint` run:

| OS | Default folder |
|---|---|
| Linux / macOS | `~/.phonebookloca/breach_data/` |
| Windows | `C:\Users\<you>\.phonebookloca\breach_data\` |

Override it with `PHONEBOOKLOCA_BREACH_DIR`. Supported: `.csv .tsv .txt .json .jsonl .sql .log` and
gzip-compressed versions (`.csv.gz`, …), including subfolders (up to 500 files).

- Every field of every line is reduced to its digits and compared with each common storage form of the
  number, so `+27 82 123 4567`, `082 123 4567`, `0027821234567` and `27821234567` all match, while a longer
  number that merely contains those digits does not.
- Result per file: **breached** (match found), **clean** (files scanned, no match) or **skipped** (folder
  empty — the output tells you where to put files).
- Hits are capped at 25 per file / 100 total (flagged "list truncated"). Very large datasets are scanned
  line by line, so multi-GB files take a while.
- The matching line is **never stored** — only file name, line number and CSV column names.
- Keep the folder outside the git repo (the repo's `.gitignore` also excludes `breach_data/` and `reports/`).

Coverage note: the offline check is only as good as the datasets you give it. A breach hit shows the number
appeared in leaked data — it does not by itself identify who uses the number.

### Earlier: v2.3.0

This release focuses on finishing features that were documented but never fully wired up, fixing real
bugs, and making the tool run cleanly on Windows and macOS, not just Linux.

### 🐛 Bug fixes
- Fixed a crash in `--le-mode` caused by a stray `returnPhoneBookLOCA` token (invalid Python).
- Fixed area-code geolocation silently failing for countries whose area codes aren't 3 digits (e.g. UK
  `020`) — it now tries the longest-to-shortest prefix match instead of assuming a fixed length.
- Fixed a first-run crash when `~/.phonebookloca` couldn't be created because its parent didn't exist yet.
- Replaced bare `except:` blocks with specific exception handling so real errors surface with `--verbose`
  instead of being silently swallowed.
- Removed the leftover duplicate "Quote Fix/Fixer" utility files (a workaround for a stale editing bug
  that no longer applies to this codebase).

### 🖥️ Cross-platform
- Colour output now renders correctly on legacy Windows consoles via `colorama` (previously ANSI codes
  only worked properly on Linux/macOS terminals).
- Added `install.ps1`, a native PowerShell installer for Windows (the existing `install.sh` only runs
  under WSL/Git Bash/Cygwin, not `cmd.exe`/native PowerShell).
- The Go scraper is now invoked cross-platform (`scraper` on Linux/macOS, `scraper.exe` on Windows) and is
  entirely optional — the tool works fully without it.

### 🔌 Previously-dormant features, now implemented
- **Confidence-scored porting detection** — VoIP type, MVNO carrier match, and historical carrier changes
  each contribute to a 0-100% confidence score with named indicators, instead of a bare true/false.
- **Confidence-scored geolocation precision** (`country` 30% / `area_code` 70% / `cell_tower` 90%), plus a
  generated Google Maps link when coordinates are available.
- **Risk-scored batch analysis** — clustering, same-carrier percentage, and VoIP ratio roll up into a
  0-100 risk score and Low/Medium/High rating, and the full report is now actually saved to disk
  (`batch_analysis_<timestamp>.json` or `--output <path>`), which the old batch command described but
  never wrote.
- **`osint` command / `--osint` flag** — generates Google dorks, public lookup-service URLs, and a breach
  reminder, and calls the previously-unused `scraper.go` binary automatically if it's been built.
- **Historical tracking surfaced in reports** — first/last seen, total lookups, and carrier-change
  detection, pulled from the `history` table that v2.2 populated but never displayed.
- **CSV and HTML export** alongside JSON for LE-mode reports (previously JSON-only despite being
  documented).
- **LE case metadata** — case type and priority are now captured and stored, not just case number/officer/
  agency.
- Area-code data moved out of the script and into `data/area_codes.json` so coverage can be extended
  without touching code — includes South African cities (Johannesburg, Cape Town, Durban, Pretoria, Port
  Elizabeth, Bloemfontein), which were missing entirely.

### 🎨 New
- Cyberpunk logo/wordmark (`assets/logo.svg`) and a square icon variant (`assets/icon.svg`) for use as a
  GitHub social-preview image or avatar.
- `push.sh` / `push.ps1` — commit-and-push helper scripts for maintaining the repo (see
  [Maintainer scripts](#-maintainer-scripts)).

-----

## 🎨 Features

| Category | Capabilities |
|---|---|
| **Core lookup** | Carrier, line type (mobile/VoIP/toll-free/etc.), timezone, validity — via Google's `libphonenumber` |
| **Geolocation** | Area-code-level location with confidence score; optional OpenCellID tower data for whitelisted keys |
| **AI briefings** | `--ai` / `ai <number>` / LE-list briefings from a free Gemini or Groq key; the number is never sent |
| **Porting analysis** | Weighted confidence score from VoIP type, MVNO carrier match, and historical carrier changes |
| **Batch analysis** | Geographic clustering, carrier concentration, VoIP ratio, 0-100 risk score, auto-saved JSON report |
| **OSINT leads** | Multi-format Google dorks + links, lookup services, WhatsApp/Telegram/Signal links, data-breach check with report files, optional Go-based web scraper |
| **LE case mode** | Case tracking (number, officer, agency, type, priority), JSON/CSV/HTML report export |
| **History** | Every lookup is tracked; first/last seen and carrier-change detection surface automatically |
| **Caching** | SQLite-backed cache so repeat lookups are instant and offline-capable |
| **Legal evidence module** | Optional, separate tool (`pbl_legal.py`) for authorised investigations - RICA requests, same-entity evidence, cell-site analysis. Gated behind a registered legal authorisation; see [below](#-legal-evidence-module-pbl_legalpy) |

-----

## 🚀 Installation

### Linux / macOS

```bash
git clone https://github.com/DezTheJackal/PhoneBookLOCA.git
cd PhoneBookLOCA
pip3 install -r requirements.txt
chmod +x PhoneBookLOCA
./PhoneBookLOCA +14155552671
```

Or for a system-wide `phonebookloca` command:

```bash
sudo ./install.sh    # choose option 2
phonebookloca +14155552671
```

### Windows

```powershell
git clone https://github.com/DezTheJackal/PhoneBookLOCA.git
cd PhoneBookLOCA
powershell -ExecutionPolicy Bypass -File install.ps1
```

This installs dependencies, optionally builds the Go scraper if Go is present, and can add a
`phonebookloca` command to your PATH. Without the installer, run it directly:

```powershell
python PhoneBookLOCA +14155552671
```

### Requirements

```
phonenumbers>=8.12.0    # Core phone number parsing/geocoding/carrier lookup
requests>=2.25.0        # HTTP requests (OpenCellID, and optionally Unwired Labs - see below)
rich>=13.0.0            # Enhanced terminal UI (optional, recommended)
colorama>=0.4.6         # Windows-only, for correct ANSI colors
```

`pbl_legal.py` (the [legal evidence module](#-legal-evidence-module-pbl_legalpy)) is a separate script in the
same repo. It needs only `phonenumbers` (already above); `requests` is optional and only used if you set
`UNWIREDLABS_API_KEY`. No extra install step - it just needs to be in the same folder as `PhoneBookLOCA`.

### Optional: free API keys (AI briefings, OpenCellID)

Run the setup wizard — it shows the exact page to open for each key *before* asking for it, checks the key
against the live service, picks a working model, and saves everything where PhoneBookLOCA loads it
automatically:

```bash
python3 setup_apis.py            # guided setup (Windows: python setup_apis.py)
python3 setup_apis.py --links    # just print the links and steps
python3 setup_apis.py --status   # what is configured, and does it still work?
```

| Service | Used for | Where to get the free key | Cost |
|---|---|---|---|
| Google Gemini | AI briefings | https://aistudio.google.com/apikey → *Create API key* | Free tier, no card |
| Groq | AI briefings (fallback) | https://console.groq.com/keys → *Create API Key* (shown once) | Free tier, no card |
| OpenCellID *(optional)* | Cell towers near the area-code location | https://opencellid.org/ → sign up → Dashboard → access token | Free, 1,000 requests/day |

Keys are saved in `~/.phonebookloca/config.json` (owner-only permissions on Linux/macOS). Real environment
variables (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENCELLID_API_KEY`) override the file. Only free services are
supported — nothing paid is ever offered.

### Optional: build the Go OSINT scraper

```bash
go build -o scraper scraper.go          # Linux/macOS
go build -o scraper.exe scraper.go      # Windows
```

Place the resulting binary next to `PhoneBookLOCA` (or on your `PATH`) and `--osint` / the `osint` command
will use it automatically. Without it, `--osint` still returns dorks and lookup URLs — you just don't get
the live web-scraper results.

-----

## 💡 Usage

```bash
# Basic lookup
./PhoneBookLOCA +14155552671

# Enhanced geolocation, porting, and history
./PhoneBookLOCA +14155552671 --geo

# Passive OSINT leads
./PhoneBookLOCA +14155552671 --osint

# Combine flags
./PhoneBookLOCA +14155552671 --geo --osint

# Batch analysis (writes a risk-scored JSON report)
./PhoneBookLOCA --batch numbers.txt

# Law enforcement case mode (prompts for case info, exports JSON/CSV/HTML)
./PhoneBookLOCA --le-mode

# Law enforcement mode over a list of numbers (case details asked once)
./PhoneBookLOCA --le-mode --batch numbers.txt

# Interactive mode
./PhoneBookLOCA
PhoneBook> +14155552671
PhoneBook> geo +14155552671
PhoneBook> osint +14155552671
PhoneBook> batch numbers.txt
PhoneBook> le-mode
PhoneBook> le-mode --batch numbers.txt
PhoneBook> help
PhoneBook> quit
```

### Command-line options

| Flag | Description |
|---|---|
| `number` | Phone number in E.164 format, e.g. `+14155552671` |
| `--geo` | Enhanced geolocation, porting analysis, and history |
| `--osint` | Passive OSINT lead generation |
| `--le-mode` | Law enforcement case mode |
| `--batch FILE` | Batch-analyze numbers from a file (one per line). Combined with `--le-mode`, runs LE mode on every number |
| `--no-cache` | Skip the local cache |
| `--output`, `-o FILE` | Save the result/report to this path |
| `--verbose`, `-v` | Verbose diagnostic logging (shows full tracebacks) |
| `--version` | Print the version and exit |

-----

## 🔧 Maintainer scripts

`push.sh` (Linux/macOS) and `push.ps1` (Windows) stage, commit, tag, and push a release to GitHub. They
run **your** git commands with **your** credentials — nothing in this repo can push on its own.

```bash
./push.sh "v2.3.0: dormant features, cross-platform, bug fixes"
```

```powershell
.\push.ps1 -Message "v2.3.0: dormant features, cross-platform, bug fixes"
```

Both scripts: confirm you're in a git repo, show `git status` before doing anything, stage all changes,
commit, offer to tag the release, and push. See the top of each file for details.

-----

## 🔒 Legal & Privacy

### ⚖️ What this tool does
- Estimates location from public area-code data
- Identifies likely VoIP/MVNO numbers and porting patterns
- Surfaces publicly documented carrier legal-compliance contacts
- Generates investigative leads and passive OSINT starting points

### ❌ What this tool does NOT do
- Provide real-time GPS tracking or live cell-tower triangulation of a number - no OSINT tool can; that
  requires signal data inside the carrier's own network equipment
- Access live carrier network/location data, by any means (including SS7)
- Bypass legal warrant/subpoena requirements
- Guarantee precise device location

This applies equally to the [legal evidence module](#-legal-evidence-module-pbl_legalpy): its `towers`
command analyses cell-site records you already lawfully hold, it does not perform live triangulation.

### 📋 For real-time tracking or subscriber records

Law enforcement must go through proper legal process. In South Africa this is two distinct instruments,
not one:
- **Historical records** (subscriber/RICA info, call data records, historical cell-site logs) — typically a
  **Section 205 subpoena** (Criminal Procedure Act) served on the operator's legal compliance department.
- **Real-time location** (ongoing tracking of a device as it moves, or a one-off "ping" right now) — a
  **RICA real-time communication-related direction from a designated judge** (RICA sections 17-18), a
  separate and stricter process. A Section 205 subpoena does not cover this.

See `data/carrier_contacts.json` for a starting list of public compliance portals. This tool does not
substitute for either process, and the legal evidence module's `auth add` command exists to record which
instrument you obtained, for which purpose, before any restricted command will run.

-----

## 🏛️ Legal Evidence Module (`pbl_legal.py`)

A separate, standalone companion script (own versioning, currently v2.6.0) for investigations carried out
under legal authority — a Section 205 subpoena, a RICA direction, a court order, or foreign legal process
(e.g. an FBI request routed through mutual legal assistance). It is **not** part of `PhoneBookLOCA`'s normal
OSINT flow and does not change any existing command.

**Core idea:** every restricted action is gated behind a legal authorisation you register first, scoped to
a specific case, purpose and list of numbers, and every allowed or denied use is written to a tamper-evident
audit log. It cannot verify that a subpoena is genuine — that's still on you and your organisation's process
— but it stops a restricted command from running at all until something is registered to cover it, and it
proves afterwards that nothing was quietly skipped or added later.

```bash
python3 pbl_legal.py auth add --case HAWKS-2026-014        # register the authorisation once per case
python3 pbl_legal.py rica request +27821234567 --case HAWKS-2026-014
python3 pbl_legal.py towers operator_records.csv --case HAWKS-2026-014
python3 pbl_legal.py link report --case HAWKS-2026-014
python3 pbl_legal.py audit verify
```

### What it does NOT do

- **No live location of any kind.** `towers` analyses cell-site records the operator has *already handed
  over* under your legal process. It does not triangulate a live signal, and nothing in this module can -
  that requires access to signal data inside the carrier's own equipment, which no outside script can reach.
- **No RICA/subscriber lookup of its own.** RICA registration data is held by the network and released only
  on legal process; `rica request` produces a request worksheet for what to ask the operator, `rica record`
  logs what they send back. Neither looks anything up itself.
- **Same-entity scores are indicators, not proof.** Every report states the weights used and says so
  explicitly - a score is a lead to corroborate, not an identification.

### `auth` — register and manage legal authorisations

```bash
python3 pbl_legal.py auth add --case HAWKS-2026-014 \
  --type s205_subpoena --reference "205/2026/014" \
  --authority "Pretoria Magistrate" --issued-to "Hawks DPCI - Capt Mokoena" \
  --issued 2026-11-01 --purposes "subscriber_info,call_data_records,cell_site_location" \
  --numbers "+27821234567,+27839876543" --doc scan_of_subpoena.pdf
```

Every number you'll later analyse must be listed here, under a purpose that covers what you're about to do
(`subscriber_info`, `call_data_records`, `cell_site_location`). A number or purpose not listed is refused,
not silently skipped, unless you pass `--only-covered` to `towers`. `--type` records which legal instrument
you have (`s205_subpoena`, `court_order`, `search_warrant`, `rica_direction`, `foreign_legal_process`,
`other`) - the tool doesn't police which instrument suits which purpose, that's your legal judgement, but it
keeps an honest record of what you said you had.

Other commands: `auth list`, `auth show <id>`, `auth revoke <id> --reason "..."`,
`auth check --case ... --purpose ... --number ...` (dry-run the gate without doing anything).

**Two-person rule (optional, recommended):** set `PBL_TWO_PERSON=1` and every new authorisation is
registered as `pending` until a *different* user runs `auth verify <id>` to activate it. Nothing restricted
runs on a pending authorisation.

### `audit` — tamper-evident log

Every allowed and denied use of a restricted command is logged with a SHA-256 hash chain - each entry
commits to the one before it, so altering or removing a past entry breaks the chain.

```bash
python3 pbl_legal.py audit show --case HAWKS-2026-014 --last 25
python3 pbl_legal.py audit verify      # proves nothing was altered or removed; prints the chain head
```

### `rica` — subscriber-information workflow

```bash
python3 pbl_legal.py rica request +27821234567 --case HAWKS-2026-014   # request worksheet (not a legal instrument)
python3 pbl_legal.py rica record +27821234567 --case HAWKS-2026-014    # log what the operator sent back
python3 pbl_legal.py rica status +27821234567 --case HAWKS-2026-014
```

`rica record` validates a South African ID's checksum and plausibility if you have one (flagging a fabricated
ID as itself a lead) but **never stores the ID number** - only a case-specific HMAC fingerprint, so the same
identity can be recognised across numbers without the raw ID ever touching disk. If two numbers turn out to
share a fingerprint, it offers to record that as same-entity evidence on the spot.

### `link` — same-entity evidence, with a transparent score

Evidence that two numbers are used by the same person or entity, built from whatever sources you have:

```bash
python3 pbl_legal.py link suggest +27821234567 +27839876543 --case HAWKS-2026-014   # scans your breach_data/ for both numbers
python3 pbl_legal.py link add +27821234567 +27839876543 --case HAWKS-2026-014 --kind imei_shared --source "CDR p.4"
python3 pbl_legal.py link report --case HAWKS-2026-014 --format all
```

Evidence kinds needing operator data (`rica_same_subscriber`, `imei_shared`, `cdr_cooccurrence`) go through
the same authorisation gate as everything else; open-source kinds (`breach_same_row`,
`breach_shared_identifier`, `analyst_observation`) don't need one. The score is a capped, documented
heuristic (noisy-OR across independent evidence *types*, not a simple sum) - every report prints the weights
used and the disclaimer that this is an indicator, never an identification.

### `towers` — cell-site analysis of operator records

Takes the CDR/cell-site file(s) the operator handed over and resolves each event to a real position instead
of a raw cell ID, flags physically impossible movements between events, and finds candidate same-entity
evidence (shared handset, repeated co-location) for you to approve.

```bash
python3 pbl_legal.py towers operator_records.csv --case HAWKS-2026-014
```

- **Column detection** is automatic for common operator export names (MSISDN, Cell_ID, LAC, Start_Time,
  etc.); if it can't find what it needs, it tells you which columns it found and you map them explicitly:
  `--map number=MSISDN --map timestamp=Start_Time`.
- **Timestamp formats** are only ever auto-detected when unambiguous; a day/month-ambiguous format (e.g.
  `05/06/2026`) is never guessed, since silently swapping day and month would corrupt the whole timeline -
  use `--date-format '%d/%m/%Y %H:%M:%S'` for those.
- **Coordinate resolution**, in order: coordinates already in the operator file → an offline OpenCellID
  database you place in `~/.phonebookloca/cell_data/` (same free database the main tool's `OPENCELLID_API_KEY`
  uses, downloaded separately from opencellid.org) → optionally Unwired Labs (see below).
- **Timing Advance (TA) ring** - if your CDRs include a GSM TA column, the distance from the tower is
  narrowed using the standard ~553.5m-per-unit conversion (GSM only; LTE/UMTS use different TA granularity
  that isn't guessed here). No API key needed - it only uses data you already have.
- **Unwired Labs multi-cell fix** (optional, free) - if your CDRs list more than one tower visible at the
  same moment (columns like `Neighbor2_CID`/`Neighbor2_Signal` or `CID2`/`Signal2` are auto-detected), set
  `UNWIREDLABS_API_KEY` and those events get a real multilateration fix from a live coverage dataset instead
  of just the serving tower's coordinates - meaningfully tighter than one tower alone. Get a free key (no
  card, forever-free Developer plan, 100 requests/day) at https://my.unwiredlabs.com/trial. Identical
  cell-ID signatures are only queried once per run. This performs no triangulation on a live signal - it's a
  lookup against a pre-built coverage database, using cell IDs that are already sitting in your CDR file.
- **Output**: `.csv`, `.json`, `.html` and a `.kml` you can open in Google Earth (time slider + coverage
  circles) or QGIS. Every input file's SHA-256 is recorded for integrity.
- `--only-covered` skips numbers the authorisation doesn't cover instead of refusing the whole run;
  `--window` sets the co-location window for same-entity suggestions (default 15 minutes).

**Accuracy, honestly stated:** coordinates straight from the operator file are exact; everything else is an
estimate, and the tool labels which is which (`confidence: high/medium/low`) in every report. For anything
going to court, a position the operator itself certifies outranks any estimate this tool computes.

-----

## 🛠️ Troubleshooting

**Poor geolocation accuracy** — area-code data only maps to the location the number *block* was
originally assigned to, which is wrong if the number has been ported. Check `--geo`'s porting-confidence
score, and add missing coverage to `data/area_codes.json` (no code changes needed).

**OpenCellID not returning towers** — run `python3 setup_apis.py --status`. OpenCellID only serves the tower
lookup to *whitelisted* keys (free for apps that contribute data); a normal key gets HTTP 403 and the tool
skips tower data (run with `--verbose` to see this). Everything else works without it.

**`--ai` says no AI key is configured** — run `python3 setup_apis.py` and add a free Gemini or Groq key.
A "rate limit" message means you hit the free tier's per-minute/daily cap; wait a minute and retry (the tool
automatically falls back to the other provider if you configured both).

**Batch analysis shows no patterns** — pattern detection needs more than 5 valid numbers to trigger; with
fewer, an absence of flagged patterns is expected, not a bug.

**Database errors** — the cache is disposable:
```bash
rm ~/.phonebookloca/intel.db     # Linux/macOS
del %USERPROFILE%\.phonebookloca\intel.db   # Windows
./PhoneBookLOCA +14155552671     # rebuilds it
```

**Something crashed with a short error message** — re-run with `--verbose` for the full traceback before
filing an issue.

**`pbl_legal.py` refuses a command with "ACCESS DENIED"** — the case, purpose or number isn't covered by an
active authorisation. Run `python3 pbl_legal.py auth list` to see what's registered, or
`auth check --case ... --purpose ... --number ...` to see exactly why. If you used `PBL_TWO_PERSON=1`, check
the authorisation isn't still `pending` (needs a *different* user to run `auth verify`).

**`pbl_legal.py towers` can't find the right columns** — it tells you which column names it found; map them
explicitly with `--map number=YourColumnName --map timestamp=YourTimeColumn`. For an ambiguous date format
(day/month order), it refuses to guess — pass `--date-format` explicitly.

-----

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Update documentation (including this README if behavior changes)
5. Submit a pull request

Credit yourself in `CONTRIBUTORS.md`.

-----

## 📜 License

MIT License — see [LICENSE](LICENSE). Free to use, modify, and distribute with attribution.

-----

## 👥 Credits & Attribution

**DezTheJackal** — original concept (v1.0), LE geolocation (v2.1), worldwide database (v2.2), and the
v2.3 update (bug fixes, cross-platform support, dormant-feature implementation).

**0xb0rn3 | oxbv1** — v1.1 OSINT Go scanner and API integration, v2.0 caching/batch-analysis foundation.

**Legal Evidence Module (`pbl_legal.py`)** — authorisation-gated RICA, same-entity evidence and cell-site
analysis tooling for authorised investigations, developed by **DezTheJackal**.

-----

## 🔗 Links

- **Repository:** https://github.com/DezTheJackal/PhoneBookLOCA
- **Issues:** https://github.com/DezTheJackal/PhoneBookLOCA/issues
- **Releases:** https://github.com/DezTheJackal/PhoneBookLOCA/releases

-----

## ⚠️ Important Disclaimers

**Law enforcement:** this tool provides investigative leads from public data — geographic approximations,
not GPS. Real-time tracking or subscriber records require proper legal authorization.

**Security researchers:** authorized use only — penetration testing with permission, OSINT on public
information, and education are fine; unauthorized tracking, stalking, or harassment are not, and are
illegal in most jurisdictions.

-----

<div align="center">

**Created by DezTheJackal** · v1.1–v2.0 contributions by 0xb0rn3 | oxbv1

⚖️ Use responsibly. Follow legal procedures. Respect privacy.

**⭐ Star this repo if you find it useful ⭐**

</div>
