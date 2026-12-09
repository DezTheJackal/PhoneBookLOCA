#!/usr/bin/env python3
"""
PhoneBookLOCA Legal Evidence Module  (pbl_legal.py)
Created by: DezTheJackal

For investigations carried out under legal authority (e.g. a Section 205 subpoena issued
at the request of SAPS / the Hawks, or foreign legal process such as an FBI request).
Everything restricted in here is GATED: it only runs when a registered, unexpired
authorisation covers the case, the purpose and every number involved, and every use is
written to a tamper-evident audit log.

  auth    register / list / show / verify / revoke / check legal authorisations
  audit   show or verify the audit log
  rica    RICA (SIM registration) request worksheet, result recording, ID validation
  link    evidence that numbers are used by the same entity, with a transparent score
  towers  cell-site analysis of operator records (precise tower-level location)

IMPORTANT - what this module is and is not
  * RICA data and cell-site data are NOT public. They are released by the networks only on
    legal process. This module cannot look them up; it organises and analyses what the
    operator returns to you.
  * 'towers' can sharpen the location beyond one serving tower's coordinates ONLY using data
    already present in the records you hold: a GSM Timing Advance value narrows the distance
    from the tower (set UNWIREDLABS_API_KEY=... for a real multi-cell fix when the CDR also
    lists neighbouring cells the handset could see at the same time - a free developer key is
    available at https://my.unwiredlabs.com/trial, 100 requests/day). Neither of these performs
    triangulation on a live signal; both work only on historical records you already lawfully
    hold, same as everything else in 'towers'.
  * 'towers' analyses records the OPERATOR has already supplied under legal process (e.g. a
    Section 205 subpoena for historical CDRs/cell-site logs, or a RICA real-time direction
    for ongoing location). It does not perform live triangulation itself - no OSINT tool
    can; that requires signal data inside the carrier's own network equipment. Which legal
    instrument is appropriate for which kind of record (historical vs real-time) is a legal
    judgement for the investigator/prosecutor, not something this tool decides.
  * The gate is an accountability control. It cannot verify that a subpoena is genuine,
    and anyone with write access to the code or database could bypass it. Use OS accounts,
    file permissions and the two-person rule (PBL_TWO_PERSON=1) to make it meaningful.
  * Same-entity scores are investigative INDICATORS, never proof of identity.

Usage examples:
    python3 pbl_legal.py auth add --case HAWKS-2026-014
    python3 pbl_legal.py rica request 0821234567 --case HAWKS-2026-014
    python3 pbl_legal.py towers operator_records.csv --case HAWKS-2026-014
    python3 pbl_legal.py link suggest 0821234567 0839876543 --case HAWKS-2026-014
    python3 pbl_legal.py link report --case HAWKS-2026-014
    python3 pbl_legal.py audit verify
    python3 pbl_legal.py                              # interactive menu (same commands, no re-typing the script name)

Requirements: Python 3.8+, phonenumbers (pip install phonenumbers). Linux, macOS, Windows.
"""

import argparse
import bisect
import csv
import getpass
import gzip
import hashlib
import hmac
import html
import json
import math
import os
import re
import secrets
import shlex
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from itertools import combinations
from pathlib import Path

try:
    import phonenumbers
except ImportError:
    sys.exit("Missing dependency: pip install phonenumbers")

try:
    import requests
except ImportError:
    requests = None  # optional - only needed for the Unwired Labs lookup

VERSION = "2.7.0"
DEFAULT_REGION = "ZA"

PURPOSES = {
    "subscriber_info": "Subscriber / RICA registration details",
    "call_data_records": "Call data records (including handset / IMEI data)",
    "cell_site_location": "Cell-site / tower location data",
}
AUTH_TYPES = ["s205_subpoena", "court_order", "search_warrant", "rica_direction",
              "foreign_legal_process", "other"]

# Evidence kinds for the same-entity assessment. 'purpose' = authorisation purpose needed
# to record/report it (None = open-source evidence). Weights are heuristics, shown in reports.
KINDS = {
    "rica_same_subscriber": {"weight": 0.80, "purpose": "subscriber_info",
                             "label": "Same registered subscriber identity (operator RICA records)"},
    "imei_shared": {"weight": 0.70, "purpose": "call_data_records",
                    "label": "Same handset (IMEI) seen with both numbers (operator records)"},
    "cdr_cooccurrence": {"weight": 0.45, "purpose": "cell_site_location",
                         "label": "Repeated co-location in cell-site records"},
    "breach_same_row": {"weight": 0.50, "purpose": None,
                        "label": "Both numbers in the same record of a breach dataset"},
    "breach_shared_identifier": {"weight": 0.45, "purpose": None,
                                 "label": "Same identifier (e-mail) tied to both numbers in breach data"},
    "messaging_profile_match": {"weight": 0.35, "purpose": None,
                                "label": "Matching messaging-app profile (analyst-observed)"},
    "analyst_observation": {"weight": 0.30, "purpose": None,
                            "label": "Other analyst observation"},
}
QUALITY = {"low": 0.6, "medium": 0.8, "high": 1.0}

USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
if USE_COLOR and os.name == "nt":
    os.system("")


def _c(code, text):
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def red(t): return _c("91", t)
def green(t): return _c("92", t)
def yellow(t): return _c("93", t)
def cyan(t): return _c("96", t)
def bold(t): return _c("1", t)


class AuthorisationError(Exception):
    """Raised when the legal-authorisation gate refuses an operation."""


# ------------------------------------------------------------------ small helpers

def base_dir():
    return Path.home() / ".phonebookloca"


def today():
    return date.today()


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def current_user():
    try:
        return getpass.getuser()
    except Exception:                                      # noqa: BLE001
        return "unknown"


def safe_name(text):
    return re.sub(r"[^\w.-]+", "_", str(text)).strip("_") or "case"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_number(raw, region=DEFAULT_REGION):
    """Normalise a phone number to E.164, or raise ValueError."""
    raw = str(raw).strip()
    digits = re.sub(r"[^\d+]", "", raw)
    tries = []
    if digits.startswith("+"):
        tries.append((digits, None))
    elif digits.startswith("00"):
        tries.append(("+" + digits[2:], None))
    else:
        tries.append((raw, region))              # local format, e.g. 082 123 4567
        tries.append(("+" + digits, None))       # international without the +, e.g. 27821234567
    for src, reg in tries:
        try:
            parsed = phonenumbers.parse(src, reg)
        except phonenumbers.NumberParseException:
            continue
        if phonenumbers.is_valid_number(parsed):
            return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    raise ValueError(f"not a valid phone number: {raw!r}")


def number_forms(e164):
    """Digit-only forms a number is commonly stored as."""
    parsed = phonenumbers.parse(e164, None)
    nsn = str(parsed.national_number)
    intl = e164.lstrip("+")
    national_fmt = re.sub(r"\D", "", phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.NATIONAL))
    return {intl, "00" + intl, national_fmt, nsn, "0" + nsn}


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def ask(prompt, default=None, required=False):
    while True:
        suffix = f" [{default}]" if default else ""
        try:
            ans = input(f"{prompt}{suffix}: ").strip()
        except EOFError:
            if required and default is None:
                print(red("\nInput ended before a required value was given - cancelled."))
                sys.exit(1)
            ans = ""
        if not ans and default is not None:
            return default
        if ans or not required:
            return ans
        print(yellow("  A value is required."))


def ask_yes_no(prompt, default=False):
    hint = "[Y/n]" if default else "[y/N]"
    try:
        ans = input(f"{prompt} {hint} ").strip().lower()
    except EOFError:
        return default
    return default if not ans else ans.startswith("y")


def parse_numbers_arg(values, region):
    out, bad = [], []
    for v in values:
        for piece in re.split(r"[,\s;]+", str(v)):
            if not piece:
                continue
            try:
                n = norm_number(piece, region)
                if n not in out:
                    out.append(n)
            except ValueError:
                bad.append(piece)
    return out, bad


# --------------------------------------------------------------------------- database

SCHEMA = """
CREATE TABLE IF NOT EXISTS authorisations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_number TEXT NOT NULL, auth_type TEXT, reference TEXT, issuing_authority TEXT,
    issued_to TEXT, issued_date TEXT, expiry_date TEXT, purposes TEXT, numbers TEXT,
    doc_name TEXT, doc_sha256 TEXT, registered_by TEXT, registered_label TEXT, registered_at TEXT,
    status TEXT, verified_by TEXT, verified_at TEXT, revoked_at TEXT, revoke_reason TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT, user TEXT, action TEXT, case_number TEXT, number TEXT, auth_id INTEGER,
    outcome TEXT, detail TEXT, prev_hash TEXT, entry_hash TEXT);
CREATE TABLE IF NOT EXISTS case_salts (case_number TEXT PRIMARY KEY, salt TEXT);
CREATE TABLE IF NOT EXISTS rica_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_number TEXT, number TEXT, auth_id INTEGER, status TEXT, registered_date TEXT,
    id_kind TEXT, id_fingerprint TEXT, id_checksum_valid INTEGER, id_plausible INTEGER,
    source_ref TEXT, source_sha256 TEXT, note TEXT, recorded_by TEXT, recorded_at TEXT);
CREATE TABLE IF NOT EXISTS evidence_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_number TEXT, number_a TEXT, number_b TEXT, kind TEXT, weight REAL,
    source_ref TEXT, fingerprint TEXT, note TEXT, auth_ids TEXT, recorded_by TEXT, recorded_at TEXT);
"""


class LegalDB:
    def __init__(self, path=None):
        path = Path(path) if path else base_dir() / "legal.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        self.path = path
        self.conn = sqlite3.connect(str(path), isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        if new:
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    # ---- audit log (hash-chained: each entry commits to the previous one)
    def audit(self, action, case=None, number=None, auth_id=None, outcome="ok", detail=""):
        rec = {"ts": now_iso(), "user": current_user(), "action": action, "case_number": case,
               "number": number, "auth_id": auth_id, "outcome": outcome, "detail": str(detail)[:500]}
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute("SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row["entry_hash"] if row else "GENESIS"
            h = hashlib.sha256((prev + "|" + json.dumps(rec, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()
            self.conn.execute(
                "INSERT INTO audit_log (ts,user,action,case_number,number,auth_id,outcome,detail,prev_hash,entry_hash)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (rec["ts"], rec["user"], action, case, number, auth_id, outcome, rec["detail"], prev, h))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def verify_chain(self):
        """Returns (ok, count_or_failed_seq, head_hash_or_reason)."""
        prev, n = "GENESIS", 0
        for r in self.conn.execute("SELECT * FROM audit_log ORDER BY seq"):
            rec = {k: r[k] for k in ("ts", "user", "action", "case_number", "number", "auth_id", "outcome", "detail")}
            if r["prev_hash"] != prev:
                return False, r["seq"], "previous-entry link broken (an entry was removed or reordered)"
            h = hashlib.sha256((prev + "|" + json.dumps(rec, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()
            if h != r["entry_hash"]:
                return False, r["seq"], "entry content was altered"
            prev, n = r["entry_hash"], n + 1
        return True, n, prev

    # ---- per-case secret used to pseudonymise identities (never leaves the database)
    def case_salt(self, case):
        row = self.conn.execute("SELECT salt FROM case_salts WHERE case_number=?", (case,)).fetchone()
        if row:
            return row["salt"]
        salt = secrets.token_hex(16)
        self.conn.execute("INSERT INTO case_salts VALUES (?,?)", (case, salt))
        return salt

    def fingerprint(self, case, kind, value):
        key = bytes.fromhex(self.case_salt(case))
        return hmac.new(key, f"{kind}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()


# ------------------------------------------------------------------- authorisation gate

def auth_state(row, on=None):
    on = on or today()
    if row["status"] == "revoked":
        return "revoked"
    if row["status"] == "pending":
        return "pending verification"
    try:
        if on < date.fromisoformat(row["issued_date"]):
            return "not yet valid"
        if row["expiry_date"] and on > date.fromisoformat(row["expiry_date"]):
            return "expired"
    except (TypeError, ValueError):
        return "invalid dates"
    return "active"


def coverage(db, case, purpose, numbers, on=None):
    """Which numbers are covered for this purpose? Returns (covered{number: auth_row}, uncovered[], reasons[])."""
    rows = db.conn.execute("SELECT * FROM authorisations WHERE case_number=? ORDER BY id", (case,)).fetchall()
    if not rows:
        return {}, list(numbers), [f"no authorisation is registered for case '{case}'"]
    covered, reasons = {}, []
    for r in rows:
        st = auth_state(r, on)
        if st != "active":
            reasons.append(f"authorisation #{r['id']} is {st}")
            continue
        if purpose not in json.loads(r["purposes"]):
            reasons.append(f"authorisation #{r['id']} does not cover '{purpose}'")
            continue
        listed = set(json.loads(r["numbers"]))
        for n in numbers:
            if n in listed and n not in covered:
                covered[n] = r
    uncovered = [n for n in numbers if n not in covered]
    if uncovered:
        reasons.append("not listed on an active authorisation covering this purpose: "
                       + ", ".join(uncovered[:5]) + ("..." if len(uncovered) > 5 else ""))
    return covered, uncovered, reasons


def require(db, case, purpose, numbers, action, only_covered=False):
    """The gate. Returns {number: auth_row} for the numbers that may be used, or raises AuthorisationError.
    Every outcome (allowed or denied) is written to the audit log."""
    covered, uncovered, reasons = coverage(db, case, purpose, numbers)
    if uncovered and (not only_covered or not covered):
        why = "; ".join(dict.fromkeys(reasons))
        db.audit(action, case, ",".join(uncovered)[:200], None, "denied", f"{purpose}: {why}")
        raise AuthorisationError(
            f"{PURPOSES.get(purpose, purpose)} requires a valid legal authorisation for case '{case}'.\n"
            f"    Reason: {why}\n"
            f"    Register one with: python3 pbl_legal.py auth add --case {case}")
    for n, r in covered.items():
        db.audit(action, case, n, r["id"], "allowed", purpose)
    if uncovered:
        db.audit(action, case, ",".join(uncovered)[:200], None, "excluded", f"{purpose}: not covered, skipped")
    return covered


def gate_or_exit(db, case, purpose, numbers, action, only_covered=False):
    try:
        return require(db, case, purpose, numbers, action, only_covered)
    except AuthorisationError as e:
        print(red("[X] ACCESS DENIED - ") + str(e))
        sys.exit(3)


# --------------------------------------------------------------------------------- auth

def cmd_auth_add(db, args):
    print(bold("\nRegister a legal authorisation"))
    case = args.case or ask("Case number", required=True)
    atype = args.type or ask(f"Type ({'/'.join(AUTH_TYPES)})", "s205_subpoena")
    if atype not in AUTH_TYPES:
        print(red(f"Unknown type '{atype}'. Choose from: {', '.join(AUTH_TYPES)}"))
        return 2
    reference = args.reference or ask("Authorisation / reference number", required=True)
    authority = args.authority or ask("Issued by (court / magistrate / agency)", required=True)
    issued_to = args.issued_to or ask("Issued to / requesting officer or unit (e.g. Hawks DPCI - Capt Name)", required=True)
    issued = args.issued or ask("Date issued (YYYY-MM-DD)", required=True)
    expiry = args.expires if args.expires is not None else ask("Expiry date (YYYY-MM-DD, blank if none)")
    try:
        d_issued = date.fromisoformat(issued)
        d_expiry = date.fromisoformat(expiry) if expiry else None
    except ValueError:
        print(red("Dates must be YYYY-MM-DD."))
        return 2
    if d_issued > today():
        print(red("The issue date is in the future - not registered."))
        return 2
    if d_expiry and d_expiry < today():
        print(red("This authorisation has already expired - not registered."))
        return 2
    if d_expiry and d_expiry < d_issued:
        print(red("Expiry is before the issue date - not registered."))
        return 2

    raw_p = args.purposes or ask(f"Purposes covered, comma-separated ({', '.join(PURPOSES)})", required=True)
    purposes = [p.strip() for p in raw_p.split(",") if p.strip()]
    bad_p = [p for p in purposes if p not in PURPOSES]
    if bad_p or not purposes:
        print(red(f"Unknown purpose(s): {', '.join(bad_p) or '(none)'}. Choose from: {', '.join(PURPOSES)}"))
        return 2

    sources = list(args.numbers or [])
    if args.numbers_file:
        try:
            sources.append(Path(args.numbers_file).read_text(encoding="utf-8"))
        except OSError as e:
            print(red(f"Cannot read numbers file: {e}"))
            return 2
    if not sources:
        sources = [ask("Numbers covered (comma-separated, any format)", required=True)]
    numbers, bad_n = parse_numbers_arg(sources, args.region)
    if bad_n:
        print(red("Not valid phone numbers: " + ", ".join(bad_n[:10])))
        return 2
    if not numbers:
        print(red("No numbers given."))
        return 2

    doc_name = doc_hash = None
    if args.doc:
        try:
            doc_hash, doc_name = sha256_file(args.doc), Path(args.doc).name
        except OSError as e:
            print(red(f"Cannot read the authorisation document: {e}"))
            return 2
    elif not args.no_doc and not ask_yes_no(
            "No scanned copy of the authorisation supplied (--doc). Register WITHOUT one? (not recommended)", False):
        print("Cancelled - re-run with --doc path/to/scan.pdf")
        return 1

    label = args.name or ask("Your name and rank (recorded with the registration)", required=True)

    print("\n" + yellow("By continuing you confirm that:"))
    print("  * you have seen the original signed authorisation,")
    print("  * it covers exactly the numbers and purposes entered above,")
    print("  * you are permitted to use it in this investigation.")
    print("Registering an authorisation that does not exist, or using it beyond its scope, may be")
    print("unlawful and will compromise the investigation. This registration is audit-logged.")
    if not args.i_confirm:
        if ask("Type I CONFIRM to continue") != "I CONFIRM":
            print("Cancelled - nothing registered.")
            return 1

    two = os.environ.get("PBL_TWO_PERSON") == "1"
    cur = db.conn.execute(
        "INSERT INTO authorisations (case_number,auth_type,reference,issuing_authority,issued_to,issued_date,expiry_date,"
        "purposes,numbers,doc_name,doc_sha256,registered_by,registered_label,registered_at,status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (case, atype, reference, authority, issued_to, issued, expiry or None, json.dumps(purposes),
         json.dumps(numbers), doc_name, doc_hash, current_user(), label, now_iso(),
         "pending" if two else "active"))
    aid = cur.lastrowid
    db.audit("auth_add", case, None, aid, "ok",
             f"{atype} ref={reference} purposes={','.join(purposes)} numbers={len(numbers)} doc={doc_hash or 'none'}")
    if two:
        print(green(f"\n[+] Registered as #{aid} but PENDING: a different user must run: "
                    f"python3 pbl_legal.py auth verify {aid}"))
    else:
        print(green(f"\n[+] Authorisation #{aid} registered and active ({len(numbers)} number(s))."))
    return 0


def cmd_auth_list(db, args):
    q = "SELECT * FROM authorisations" + (" WHERE case_number=?" if args.case else "") + " ORDER BY id"
    rows = db.conn.execute(q, (args.case,) if args.case else ()).fetchall()
    if not rows:
        print("No authorisations registered.")
        return 0
    print(f"\n{'ID':<4} {'Case':<18} {'Type':<20} {'Reference':<16} {'Issued':<11} {'Expires':<11} {'State':<22} Numbers")
    print("-" * 118)
    for r in rows:
        print(f"{r['id']:<4} {r['case_number'][:17]:<18} {r['auth_type']:<20} {r['reference'][:15]:<16} "
              f"{r['issued_date']:<11} {(r['expiry_date'] or 'none'):<11} {auth_state(r):<22} {len(json.loads(r['numbers']))}")
    print()
    return 0


def cmd_auth_show(db, args):
    r = db.conn.execute("SELECT * FROM authorisations WHERE id=?", (args.id,)).fetchone()
    if not r:
        print(red("No such authorisation."))
        return 2
    print(bold(f"\nAuthorisation #{r['id']}  -  {auth_state(r).upper()}"))
    for label, key in (("Case", "case_number"), ("Type", "auth_type"), ("Reference", "reference"),
                       ("Issued by", "issuing_authority"), ("Issued to", "issued_to"), ("Issued", "issued_date"),
                       ("Expires", "expiry_date"), ("Document", "doc_name"), ("Document SHA-256", "doc_sha256"),
                       ("Registered by", "registered_by"), ("Name/rank given", "registered_label"),
                       ("Registered at", "registered_at"), ("Verified by", "verified_by"),
                       ("Revoked at", "revoked_at"), ("Revoke reason", "revoke_reason")):
        if r[key]:
            print(f"  {label:<18} {r[key]}")
    print(f"  {'Purposes':<18} {', '.join(json.loads(r['purposes']))}")
    print(f"  {'Numbers':<18} {', '.join(json.loads(r['numbers']))}\n")
    return 0


def cmd_auth_revoke(db, args):
    r = db.conn.execute("SELECT * FROM authorisations WHERE id=?", (args.id,)).fetchone()
    if not r:
        print(red("No such authorisation."))
        return 2
    reason = args.reason or ask("Reason for revoking", required=True)
    db.conn.execute("UPDATE authorisations SET status='revoked', revoked_at=?, revoke_reason=? WHERE id=?",
                    (now_iso(), reason, args.id))
    db.audit("auth_revoke", r["case_number"], None, args.id, "ok", reason)
    print(green(f"[+] Authorisation #{args.id} revoked. Restricted features no longer work under it."))
    return 0


def cmd_auth_verify(db, args):
    r = db.conn.execute("SELECT * FROM authorisations WHERE id=?", (args.id,)).fetchone()
    if not r:
        print(red("No such authorisation."))
        return 2
    if r["status"] != "pending":
        print(yellow(f"Authorisation #{args.id} is not pending (state: {auth_state(r)})."))
        return 1
    if r["registered_by"] == current_user():
        db.audit("auth_verify", r["case_number"], None, args.id, "denied", "same user cannot verify own registration")
        print(red("[X] Two-person rule: a DIFFERENT user than the one who registered it must verify."))
        return 3
    print(f"Verify authorisation #{r['id']} for case {r['case_number']}: {r['auth_type']} ref {r['reference']}, "
          f"{len(json.loads(r['numbers']))} number(s), purposes {', '.join(json.loads(r['purposes']))}")
    if not args.i_confirm and ask("Type I CONFIRM once you have checked the original document") != "I CONFIRM":
        print("Cancelled.")
        return 1
    db.conn.execute("UPDATE authorisations SET status='active', verified_by=?, verified_at=? WHERE id=?",
                    (current_user(), now_iso(), args.id))
    db.audit("auth_verify", r["case_number"], None, args.id, "ok", "verified")
    print(green(f"[+] Authorisation #{args.id} is now active."))
    return 0


def cmd_auth_check(db, args):
    numbers, bad = parse_numbers_arg(args.number, args.region)
    if bad or not numbers:
        print(red("Give at least one valid --number."))
        return 2
    try:
        require(db, args.case, args.purpose, numbers, "auth_check")
    except AuthorisationError as e:
        print(red("[X] DENIED - ") + str(e))
        return 3
    print(green(f"[OK] '{args.purpose}' is allowed for {len(numbers)} number(s) under case {args.case}."))
    return 0


# -------------------------------------------------------------------------------- audit

def cmd_audit(db, args):
    if args.audit_cmd == "verify":
        ok, n, info = db.verify_chain()
        if ok:
            print(green(f"[OK] Audit log intact: {n} entries."))
            print(f"Chain head: {info}")
            print("Record the chain head in the case file - it lets you prove later that nothing was removed.")
            return 0
        print(red(f"[X] AUDIT LOG TAMPERING DETECTED at entry #{n}: {info}"))
        return 4
    q = "SELECT * FROM audit_log" + (" WHERE case_number=?" if args.case else "") + " ORDER BY seq DESC LIMIT ?"
    params = ((args.case,) if args.case else ()) + (args.last,)
    rows = list(reversed(db.conn.execute(q, params).fetchall()))
    if not rows:
        print("Audit log is empty.")
        return 0
    print(f"\n{'#':<5} {'Time':<20} {'User':<12} {'Action':<18} {'Case':<16} {'Outcome':<9} Detail")
    print("-" * 120)
    for r in rows:
        print(f"{r['seq']:<5} {r['ts']:<20} {r['user'][:11]:<12} {r['action'][:17]:<18} "
              f"{(r['case_number'] or '-')[:15]:<16} {r['outcome']:<9} {(r['detail'] or '')[:60]}")
    print()
    return 0


# --------------------------------------------------------------------------------- RICA

def sa_id_check(value):
    """Validate a South African ID number: 13 digits, Luhn checksum, plausible date of birth.
    Returns flags only - the date of birth / gender are deliberately NOT extracted or stored."""
    v = re.sub(r"\D", "", value or "")
    if len(v) != 13:
        return {"checksum_valid": False, "plausible": False, "reason": "not 13 digits"}
    total = 0
    for i, ch in enumerate(reversed(v)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    valid = total % 10 == 0
    yy, mm, dd = int(v[0:2]), int(v[2:4]), int(v[4:6])
    plausible = False
    for century in (1900, 2000):
        try:
            dob = date(century + yy, mm, dd)
        except ValueError:
            continue
        age = (today() - dob).days / 365.25
        if 0 <= age <= 120:
            plausible = True
    plausible = plausible and v[10] in ("0", "1")
    return {"checksum_valid": valid, "plausible": plausible,
            "reason": "" if (valid and plausible) else "checksum or date/citizenship digits invalid"}


def normalise_identity(kind, value):
    if kind == "sa_id":
        return re.sub(r"\D", "", value)
    if kind in ("passport", "company_reg"):
        return re.sub(r"[^A-Z0-9]", "", value.upper())
    return value.strip().lower()


RICA_GUIDANCE = (
    "RICA registration data is held by the mobile network and is released only on legal process\n"
    "(e.g. a Section 205 subpoena). It cannot be looked up from public sources, and any website that claims\n"
    "to is not a lawful source. Use 'rica request' to prepare the request, then 'rica record' to log the answer.")


def cmd_rica(db, args):
    try:
        number = norm_number(args.number, args.region)
    except ValueError as e:
        print(red(str(e)))
        return 2
    case = args.case

    if args.rica_cmd == "request":
        auths = gate_or_exit(db, case, "subscriber_info", [number], "rica_request")
        a = auths[number]
        parsed = phonenumbers.parse(number, None)
        from phonenumbers import carrier as pn_carrier
        network = pn_carrier.name_for_number(parsed, "en") or "unknown"
        out_dir = base_dir() / "reports" / "legal" / safe_name(case)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"RICA_REQUEST_{number.lstrip('+')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        path.write_text(
            f"# RICA / subscriber-information request WORKSHEET\n\n"
            f"**This worksheet is NOT a legal instrument.** It helps prepare the request that the issuing officer serves "
            f"on the network under the authorisation below.\n\n"
            f"- Case: {case}\n- Number: {number}\n"
            f"- Network (from the number range - may be outdated if the number was ported; confirm the serving "
            f"network): {network}\n"
            f"- Authorisation: #{a['id']} {a['auth_type']} ref {a['reference']} issued by {a['issuing_authority']} "
            f"to {a['issued_to']} on {a['issued_date']} (expires {a['expiry_date'] or 'no expiry'})\n"
            f"- Authorisation document SHA-256: {a['doc_sha256'] or 'none recorded'}\n"
            f"- Prepared by: {current_user()} on {now_iso()}\n\n"
            "## Information to request (only what the authorisation covers)\n\n"
            "1. Registered subscriber: full name, identity / passport number, registered address, contact details.\n"
            "2. Registration details: date of registration, RICA agent / channel and agent identifier, copies of the "
            "proof of identity and residence held.\n"
            "3. SIM details: ICCID, IMSI, activation date, SIM-swap and replacement history with dates, "
            "number-portability history.\n"
            "4. Account type (prepaid / contract) and status (active / suspended / deactivated) with dates.\n"
            "5. Other numbers registered under the same identity, if the authorisation extends to them.\n"
            "6. Period covered: ____ to ____\n\n"
            "## Return format\n\n"
            "Ask for a signed, dated response from the operator's legal/compliance function (certified or "
            "affidavit-backed if the issuing officer requires it for court). Log the response with:\n\n"
            f"    python3 pbl_legal.py rica record {number} --case {case}\n\n"
            "## Reminder\n\n"
            "RICA registrations are only as reliable as the registering agent and subscriber were honest: "
            "registrations under someone else's identity are known to occur. Treat the result as a lead to "
            "corroborate, not as proof of who uses the number.\n", encoding="utf-8")
        print(green(f"[+] Request worksheet saved: {path}"))
        return 0

    if args.rica_cmd == "status":
        try:
            gate_or_exit(db, case, "subscriber_info", [number], "rica_status")
        except SystemExit:
            print("\n" + RICA_GUIDANCE)
            raise
        rows = db.conn.execute("SELECT * FROM rica_records WHERE case_number=? AND number=? ORDER BY id",
                               (case, number)).fetchall()
        if not rows:
            print(yellow(f"\nNo RICA record on file for {number} in case {case}.\n") + RICA_GUIDANCE + "\n")
            return 0
        print(bold(f"\nRICA records for {number} (case {case})"))
        for r in rows:
            print(f"  #{r['id']}  {r['status'].upper():<14} registered: {r['registered_date'] or 'unknown':<11} "
                  f"source: {r['source_ref'] or '-'}  recorded {r['recorded_at']} by {r['recorded_by']}")
            if r["id_fingerprint"]:
                flags = ""
                if r["id_kind"] == "sa_id":
                    flags = (f"  checksum {'OK' if r['id_checksum_valid'] else red('INVALID')}, "
                             f"plausible {'yes' if r['id_plausible'] else red('NO')}")
                print(f"       identity fingerprint {r['id_fingerprint'][:12]} ({r['id_kind']}){flags}")
            if r["note"]:
                print(f"       note: {r['note']}")
        print()
        return 0

    # record
    auths = gate_or_exit(db, case, "subscriber_info", [number], "rica_record")
    a = auths[number]
    status = args.status or ask("Result from the operator (registered / not_registered / inconclusive)", required=True)
    if status not in ("registered", "not_registered", "inconclusive"):
        print(red("Status must be registered, not_registered or inconclusive."))
        return 2
    reg_date = args.reg_date if args.reg_date is not None else ask("Registration date (YYYY-MM-DD, blank if unknown)")
    if reg_date:
        try:
            date.fromisoformat(reg_date)
        except ValueError:
            print(red("Registration date must be YYYY-MM-DD."))
            return 2
    id_kind = id_fp = None
    checksum = plausible = None
    if status == "registered":
        id_kind = args.id_kind or ask("Identity type (sa_id / passport / company_reg / other / none)", "none")
        if id_kind not in ("sa_id", "passport", "company_reg", "other", "none"):
            print(red("Unknown identity type."))
            return 2
        if id_kind != "none":
            try:
                raw_id = getpass.getpass("Registered identity number (hidden; NOT stored - only a fingerprint is): ")
            except EOFError:
                raw_id = ""
            norm = normalise_identity(id_kind, raw_id)
            if norm:
                id_fp = db.fingerprint(case, id_kind, norm)
                if id_kind == "sa_id":
                    chk = sa_id_check(norm)
                    checksum, plausible = int(chk["checksum_valid"]), int(chk["plausible"])
                    if not (chk["checksum_valid"] and chk["plausible"]):
                        print(yellow("  [!] This is not a valid South African ID number (" + chk["reason"] +
                                     "). A fabricated ID on a RICA registration is itself a lead."))
            else:
                id_kind = "none"
    ref = args.ref if args.ref is not None else ask("Operator response reference / date received")
    src_hash = None
    if args.doc:
        try:
            src_hash = sha256_file(args.doc)
        except OSError as e:
            print(red(f"Cannot read the response document: {e}"))
            return 2
    note = args.note if args.note is not None else ask("Note (optional)")
    db.conn.execute(
        "INSERT INTO rica_records (case_number,number,auth_id,status,registered_date,id_kind,id_fingerprint,"
        "id_checksum_valid,id_plausible,source_ref,source_sha256,note,recorded_by,recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (case, number, a["id"], status, reg_date or None, id_kind if id_fp else None, id_fp, checksum, plausible,
         ref or None, src_hash, note or None, current_user(), now_iso()))
    db.audit("rica_record", case, number, a["id"], "ok",
             f"status={status} identity={'fingerprinted' if id_fp else 'none'} doc={src_hash or 'none'}")
    print(green("[+] RICA result recorded (identity stored only as a case-specific fingerprint)."))

    if id_fp:
        others = db.conn.execute(
            "SELECT DISTINCT number FROM rica_records WHERE case_number=? AND id_fingerprint=? AND number<>?",
            (case, id_fp, number)).fetchall()
        for o in others:
            other = o["number"]
            print(yellow(f"  [!] Same registered identity as {other} (fingerprint {id_fp[:12]})."))
            if ask_yes_no(f"  Record this as 'same registered subscriber' evidence linking {number} and {other}?", True):
                try:
                    record_evidence(db, case, number, other, "rica_same_subscriber",
                                    f"RICA records #{a['id']} fingerprint {id_fp[:12]}", id_fp,
                                    "same identity fingerprint in operator RICA records")
                    print(green("  [+] Link evidence recorded."))
                except AuthorisationError as e:
                    print(red("  [X] " + str(e)))
    return 0


# -------------------------------------------------------------- same-entity evidence

def pair_of(a, b):
    return tuple(sorted((a, b)))


def record_evidence(db, case, a, b, kind, source_ref, fingerprint=None, note="", weight=None, quality="high"):
    """Store one piece of linking evidence. Restricted kinds go through the gate first."""
    if kind not in KINDS:
        raise ValueError(f"unknown evidence kind {kind}")
    if a == b:
        raise ValueError("a link needs two different numbers")
    spec = KINDS[kind]
    auth_ids = []
    if spec["purpose"]:
        covered = require(db, case, spec["purpose"], [a, b], f"link_add:{kind}")
        auth_ids = sorted({r["id"] for r in covered.values()})
    w = weight if weight is not None else spec["weight"] * QUALITY.get(quality, 1.0)
    na, nb = pair_of(a, b)
    db.conn.execute(
        "INSERT INTO evidence_links (case_number,number_a,number_b,kind,weight,source_ref,fingerprint,note,auth_ids,"
        "recorded_by,recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (case, na, nb, kind, round(float(w), 3), source_ref, fingerprint, note, json.dumps(auth_ids),
         current_user(), now_iso()))
    db.audit("link_evidence", case, f"{na}~{nb}", auth_ids[0] if auth_ids else None, "ok", f"{kind} w={w:.2f}")


def score_pair(evidence):
    """Heuristic indicator score. Best weight per evidence KIND, combined across kinds with noisy-OR;
    capped at 0.95; analyst-only evidence capped at 0.35. This is NOT a statistical probability."""
    best = {}
    for e in evidence:
        best[e["kind"]] = max(best.get(e["kind"], 0.0), float(e["weight"]))
    if not best:
        return {"score": 0.0, "label": "no evidence", "independent_kinds": 0}
    p = 1.0
    for w in best.values():
        p *= (1.0 - w)
    score = min(1.0 - p, 0.95)
    if set(best) <= {"analyst_observation", "messaging_profile_match"}:
        score = min(score, 0.35)
    kinds = len(best)
    if score < 0.30:
        label = "insufficient"
    elif score < 0.60:
        label = "possible link"
    elif score < 0.85 or kinds < 2:
        label = "strong indicators"
    else:
        label = "very strong indicators (multiple independent source types)"
    return {"score": round(score, 2), "label": label, "independent_kinds": kinds}


LINK_DISCLAIMER = ("This is an investigative INDICATOR derived from the evidence listed, not proof that the numbers are "
                   "used by the same person. Operator records can reflect shared devices, shared registrations or "
                   "identity misuse. Attribution to a person needs corroboration (e.g. operator-certified subscriber "
                   "records, device seizure) and is for the investigator and the court to assess. Scores are "
                   "heuristics; the weights used are listed in this report so they can be challenged.")


def clusters(pairs, threshold=0.60):
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for (a, b), info in pairs.items():
        if info["score"] >= threshold:
            parent[find(a)] = find(b)
    groups = defaultdict(set)
    for n in list(parent):
        groups[find(n)].add(n)
    return [sorted(g) for g in groups.values() if len(g) > 1]


def mask_email(e):
    user, _, dom = e.partition("@")
    return (user[:1] + "***@" + dom) if dom else e[:1] + "***"


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def scan_breach_for_links(db, case, numbers, folder, max_files=500, max_hits=200):
    """Open-source discovery: look in locally held breach files for rows containing target numbers.
    Returns proposals [(kind, a, b, ref, fingerprint, note, shown)]. Raw e-mails are never stored."""
    forms = {}
    for n in numbers:
        for f in number_forms(n):
            forms[f] = n
    field_split = re.compile(r"[,;\t|\"':=<>\[\]{}]")
    suffixes = {".csv", ".tsv", ".txt", ".json", ".jsonl", ".sql", ".log"}
    files = []
    for f in sorted(Path(folder).rglob("*")) if Path(folder).exists() else []:
        base = f.name[:-3] if f.name.lower().endswith(".gz") else f.name
        if f.is_file() and not f.name.startswith(".") and Path(base).suffix.lower() in suffixes:
            files.append(f)
            if len(files) >= max_files:
                break
    same_row, ident = {}, defaultdict(lambda: defaultdict(list))
    hits = 0
    for f in files:
        opener = gzip.open if f.name.lower().endswith(".gz") else open
        rel = str(f.relative_to(folder))
        try:
            with opener(f, "rt", encoding="utf-8", errors="ignore") as fh:
                for lineno, line in enumerate(fh, 1):
                    if not any(ch.isdigit() for ch in line):
                        continue
                    matched = {forms[d] for d in (re.sub(r"\D", "", fld) for fld in field_split.split(line))
                               if d in forms}
                    if not matched:
                        continue
                    hits += 1
                    ref = f"{rel}:{lineno}"
                    if len(matched) >= 2:
                        for x, y in combinations(sorted(matched), 2):
                            same_row.setdefault((x, y), []).append(ref)
                    for email in set(m.lower() for m in EMAIL_RE.findall(line)):
                        for n in matched:
                            ident[email][n].append(ref)
                    if hits >= max_hits:
                        break
        except (OSError, EOFError, gzip.BadGzipFile):
            continue
        if hits >= max_hits:
            break
    proposals = []
    for (x, y), refs in same_row.items():
        proposals.append(("breach_same_row", x, y, "; ".join(refs[:5]), None,
                          f"both numbers in the same record ({len(refs)} record(s))", None))
    for email, per in ident.items():
        nums = sorted(per)
        if len(nums) < 2:
            continue
        fp = db.fingerprint(case, "email", email)
        for x, y in combinations(nums, 2):
            if set(per[x]) == set(per[y]):
                continue                      # same records only: already covered by breach_same_row
            refs = per[x][:3] + per[y][:3]
            proposals.append(("breach_shared_identifier", x, y, "; ".join(refs), fp,
                              f"same e-mail identifier (fingerprint {fp[:8]}) tied to both numbers", mask_email(email)))
    return proposals


def cmd_link(db, args):
    case = args.case
    if args.link_cmd == "add":
        a, b = norm_number(args.number_a, args.region), norm_number(args.number_b, args.region)
        kind = args.kind
        weight = None
        if kind == "analyst_observation":
            weight = round(min(max(float(args.strength if args.strength is not None else 0.2), 0.05), 0.40), 2)
        try:
            record_evidence(db, case, a, b, kind, args.source or "analyst entry", None, args.note or "",
                            weight, args.quality)
        except AuthorisationError as e:
            print(red("[X] ACCESS DENIED - ") + str(e))
            return 3
        print(green(f"[+] Evidence recorded: {kind} linking {a} and {b}."))
        return 0

    if args.link_cmd == "suggest":
        numbers, bad = parse_numbers_arg(args.numbers, args.region)
        if bad or len(numbers) < 2:
            print(red("Give at least two valid numbers."))
            return 2
        folder = Path(os.environ.get("PHONEBOOKLOCA_BREACH_DIR") or base_dir() / "breach_data").expanduser()
        print(f"Scanning breach files in {folder} for {len(numbers)} number(s)...")
        props = scan_breach_for_links(db, case, numbers, folder)
        db.audit("link_suggest", case, ",".join(numbers)[:200], None, "ok", f"{len(props)} proposal(s)")
        if not props:
            print(yellow("No links found in the breach files (nothing to propose)."))
            return 0
        recorded = 0
        for kind, x, y, ref, fp, note, shown in props:
            print(f"\n  {KINDS[kind]['label']}\n  {x}  <->  {y}\n  {note}" + (f"\n  identifier (masked): {shown}" if shown else "")
                  + f"\n  source: {ref}")
            if args.yes or ask_yes_no("  Record this as evidence?", False):
                record_evidence(db, case, x, y, kind, ref, fp, note)
                recorded += 1
        print(green(f"\n[+] {recorded} evidence item(s) recorded.") if recorded else "\nNothing recorded.")
        return 0

    rows = db.conn.execute("SELECT * FROM evidence_links WHERE case_number=? ORDER BY id", (case,)).fetchall()

    def usable(r):
        spec = KINDS.get(r["kind"], {})
        if not spec.get("purpose"):
            return True
        cov, unc, _ = coverage(db, case, spec["purpose"], [r["number_a"], r["number_b"]])
        return not unc

    if args.link_cmd == "show":
        a, b = pair_of(norm_number(args.number_a, args.region), norm_number(args.number_b, args.region))
        mine = [r for r in rows if (r["number_a"], r["number_b"]) == (a, b)]
        shown = [r for r in mine if usable(r)]
        info = score_pair(shown)
        print(bold(f"\n{a}  <->  {b}:  {info['label']}  (indicator score {info['score']}, "
                   f"{info['independent_kinds']} independent source type(s))"))
        for r in mine:
            ok = usable(r)
            print(f"  #{r['id']} {r['kind']:<26} w={r['weight']:<5} {r['source_ref'][:60]}"
                  + ("" if ok else red("   WITHHELD (authorisation not currently valid)")))
        print("\n" + LINK_DISCLAIMER + "\n")
        return 0

    # report
    included, withheld = [], 0
    for r in rows:
        if usable(r):
            included.append(r)
        else:
            withheld += 1
    by_pair = defaultdict(list)
    for r in included:
        by_pair[(r["number_a"], r["number_b"])].append(r)
    pairs = {p: score_pair(ev) for p, ev in by_pair.items()}
    groups = clusters(pairs, 0.60)
    out_dir = base_dir() / "reports" / "legal" / safe_name(case)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"LINKS_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    ranked = sorted(pairs.items(), key=lambda kv: -kv[1]["score"])
    data = {"case": case, "generated": now_iso(), "tool_version": VERSION, "operator": current_user(),
            "disclaimer": LINK_DISCLAIMER, "weights": {k: v["weight"] for k, v in KINDS.items()},
            "evidence_withheld_authorisation_not_valid": withheld,
            "clusters_score_ge_0.60": groups,
            "pairs": [{"numbers": list(p), **info, "evidence": [
                {"kind": e["kind"], "weight": e["weight"], "source": e["source_ref"], "note": e["note"],
                 "recorded_by": e["recorded_by"], "recorded_at": e["recorded_at"],
                 "fingerprint": (e["fingerprint"] or "")[:12] or None} for e in by_pair[p]]}
                for p, info in ranked]}
    fmt = args.format
    written = []
    if fmt in ("json", "all"):
        stem.with_suffix(".json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        written.append(stem.with_suffix(".json"))
    if fmt in ("md", "all"):
        lines = [f"# Same-entity indicator report - case {case}", "", f"Generated {data['generated']} by {data['operator']} "
                 f"(pbl_legal {VERSION})", "", f"> {LINK_DISCLAIMER}", "", "## Summary", "",
                 "| Number A | Number B | Indicator | Score | Independent source types |", "|---|---|---|---|---|"]
        for p, info in ranked:
            lines.append(f"| {p[0]} | {p[1]} | {info['label']} | {info['score']} | {info['independent_kinds']} |")
        if groups:
            lines += ["", "## Groups (pairs scoring 0.60 or more, joined)", ""] + [f"- {', '.join(g)}" for g in groups]
        lines += ["", "## Evidence", ""]
        for p, info in ranked:
            lines += [f"### {p[0]} <-> {p[1]}  ({info['label']}, {info['score']})", "",
                      "| Kind | Weight | Source | Recorded |", "|---|---|---|---|"]
            for e in by_pair[p]:
                lines.append(f"| {e['kind']} | {e['weight']} | {e['source_ref']} | {e['recorded_by']} {e['recorded_at']} |")
            lines.append("")
        if withheld:
            lines += [f"_{withheld} restricted evidence item(s) withheld: the authorisation covering them is not currently valid._", ""]
        lines += ["## Scoring weights used", "", "| Kind | Base weight | Description |", "|---|---|---|"]
        lines += [f"| {k} | {v['weight']} | {v['label']} |" for k, v in KINDS.items()]
        stem.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(stem.with_suffix(".md"))
    if fmt in ("html", "all"):
        esc = html.escape
        rows_html = "".join(f"<tr><td>{esc(p[0])}</td><td>{esc(p[1])}</td><td>{esc(i['label'])}</td><td>{i['score']}</td>"
                            f"<td>{i['independent_kinds']}</td></tr>" for p, i in ranked)
        ev_html = ""
        for p, info in ranked:
            ev_html += f"<h3>{esc(p[0])} &harr; {esc(p[1])} &mdash; {esc(info['label'])} ({info['score']})</h3><table><tr><th>Kind</th><th>Weight</th><th>Source</th><th>Recorded</th></tr>"
            ev_html += "".join(f"<tr><td>{esc(e['kind'])}</td><td>{e['weight']}</td><td>{esc(e['source_ref'] or '')}</td>"
                               f"<td>{esc(e['recorded_by'])} {esc(e['recorded_at'])}</td></tr>" for e in by_pair[p]) + "</table>"
        w_html = "".join(f"<tr><td>{esc(k)}</td><td>{v['weight']}</td><td>{esc(v['label'])}</td></tr>" for k, v in KINDS.items())
        g_html = "".join(f"<li>{esc(', '.join(g))}</li>" for g in groups)
        page = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Same-entity indicators - {esc(case)}</title>"
                "<style>body{font-family:'Courier New',monospace;background:#0a0014;color:#7ef9ff;padding:2em}"
                "h1{color:#ff00e6}h2,h3{color:#00f0ff}table{border-collapse:collapse;width:100%;margin-bottom:1em}"
                "th,td{border:1px solid #00f0ff55;padding:6px 10px;text-align:left;font-size:13px}th{color:#ff6bf0}"
                ".warn{color:#ffd166;border:1px solid #ffd16688;padding:10px}</style></head><body>"
                f"<h1>Same-entity indicator report &mdash; case {esc(case)}</h1>"
                f"<p>Generated {esc(data['generated'])} by {esc(data['operator'])} (pbl_legal {VERSION})</p>"
                f"<p class='warn'>{esc(LINK_DISCLAIMER)}</p><h2>Summary</h2><table><tr><th>Number A</th><th>Number B</th>"
                f"<th>Indicator</th><th>Score</th><th>Independent source types</th></tr>{rows_html}</table>"
                + (f"<h2>Groups (score 0.60 or more)</h2><ul>{g_html}</ul>" if groups else "")
                + f"<h2>Evidence</h2>{ev_html}"
                + (f"<p><em>{withheld} restricted evidence item(s) withheld: authorisation not currently valid.</em></p>" if withheld else "")
                + f"<h2>Scoring weights used</h2><table><tr><th>Kind</th><th>Base weight</th><th>Description</th></tr>{w_html}</table>"
                "</body></html>")
        stem.with_suffix(".html").write_text(page, encoding="utf-8")
        written.append(stem.with_suffix(".html"))
    db.audit("link_report", case, None, None, "ok", f"pairs={len(pairs)} withheld={withheld} files={len(written)}")
    print(bold(f"\nSame-entity indicators - case {case}"))
    if not ranked:
        print(yellow("No evidence recorded yet."))
    for p, info in ranked:
        print(f"  {p[0]}  <->  {p[1]}   {info['label']}   (score {info['score']}, {info['independent_kinds']} source type(s))")
    for g in groups:
        print(cyan("  Group: ") + ", ".join(g))
    if withheld:
        print(yellow(f"  {withheld} restricted evidence item(s) withheld (authorisation not currently valid)."))
    print("\n" + LINK_DISCLAIMER + "\n")
    for w in written:
        print(green(f"[+] Saved: {w}"))
    return 0


# ----------------------------------------------------------------------- cell-site analysis

COLUMN_SYNONYMS = {
    "timestamp": ["timestamp", "datetime", "date_time", "start_time", "starttime", "call_start", "call_start_time",
                  "event_time", "eventtime", "time", "date"],
    "number": ["msisdn", "a_number", "anumber", "subscriber", "subscriber_number", "number", "calling_number",
               "served_msisdn", "served_number", "cli"],
    "cid": ["cell_id", "cellid", "cid", "ci", "cell", "cell_identity", "sector_id", "cgi_ci"],
    "lac": ["lac", "tac", "area", "location_area", "location_area_code", "tracking_area"],
    "mcc": ["mcc"], "mnc": ["mnc", "net"],
    "lat": ["lat", "latitude", "tower_lat", "site_lat", "cell_lat", "y"],
    "lon": ["lon", "lng", "long", "longitude", "tower_lon", "site_lon", "cell_lon", "x"],
    "range": ["range", "radius", "range_m", "accuracy", "accuracy_m", "coverage_radius"],
    "site": ["site", "site_name", "tower", "tower_name", "cell_name", "site_id"],
    "imei": ["imei", "imei_number", "device_imei", "served_imei"],
    "event": ["event", "event_type", "call_type", "service", "service_type", "type"],
    "radio": ["radio", "rat", "network_type", "bearer", "technology", "cell_type"],
    "signal": ["signal", "signal_strength", "rssi", "rsrp", "rscp", "dbm"],
    "ta": ["ta", "timing_advance", "timingadvance"],
}
NEIGHBOR_FIELD_RE = re.compile(r"(?:neighbou?r_?)(\d+)_?(cid|lac|signal|rssi|rsrp)")
NEIGHBOR_SUFFIX_RE = re.compile(r"(cid|lac|signal|rssi|rsrp)_?(\d+)")


def detect_neighbor_columns(headers):
    """Find neighbour-cell columns, accepting either naming convention:
    'neighbor2_cid' (prefix-numbered) or 'cid2' (suffix-numbered). Returns
    {index: {field: header_index}}, excluding index 1 (that's the serving cell,
    already handled by the normal cid/lac/signal columns)."""
    out = defaultdict(dict)
    for i, h in enumerate(headers):
        hn = norm_header(h)
        m = NEIGHBOR_FIELD_RE.fullmatch(hn)
        if m:
            idx, field = int(m.group(1)), m.group(2)
        else:
            m = NEIGHBOR_SUFFIX_RE.fullmatch(hn)
            if not m:
                continue
            field, idx = m.group(1), int(m.group(2))
        if idx == 1:
            continue
        out[idx][{"rssi": "signal", "rsrp": "signal"}.get(field, field)] = i
    return {k: v for k, v in out.items() if "cid" in v}
ISO_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M",
               "%Y%m%d%H%M%S", "%Y-%m-%d"]
IMPLAUSIBLE_KMH = 250.0


def norm_header(h):
    return re.sub(r"[\s\-]+", "_", (h or "").strip().lower())


def open_text(path):
    if str(path).lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8-sig", errors="replace", newline="")
    return open(path, "r", encoding="utf-8-sig", errors="replace", newline="")


def sniff_reader(fh):
    sample = fh.read(8192)
    fh.seek(0)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return csv.reader(fh, dialect)


def map_columns(headers, overrides):
    hn = [norm_header(h) for h in headers]
    mapping = {}
    for field, syns in COLUMN_SYNONYMS.items():
        for s in syns:
            if s in hn:
                mapping[field] = hn.index(s)
                break
    for item in overrides or []:
        if "=" not in item:
            raise ValueError(f"--map expects field=Column, got {item!r}")
        field, col = item.split("=", 1)
        if field not in COLUMN_SYNONYMS:
            raise ValueError(f"unknown field '{field}' (choose from {', '.join(COLUMN_SYNONYMS)})")
        if norm_header(col) not in hn:
            raise ValueError(f"column '{col}' not found in the file (columns: {', '.join(headers)})")
        mapping[field] = hn.index(norm_header(col))
    return mapping


def clean_ts(value):
    v = (value or "").strip()
    v = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", v)
    v = re.sub(r"\.\d+$", "", v)
    return v


def _try(s, f):
    try:
        datetime.strptime(s, f)
        return True
    except ValueError:
        return False


def detect_time_format(samples, explicit=None):
    if not samples:
        raise ValueError("no timestamp values found in the timestamp column")
    if explicit:
        for s in samples:
            datetime.strptime(clean_ts(s), explicit)           # raises ValueError -> reported to the user
        return explicit
    ok = [f for f in ISO_FORMATS if all(_try(clean_ts(s), f) for s in samples)]
    if ok:
        return ok[0]
    raise ValueError("could not determine the timestamp format. Day/month formats such as dd/mm/yyyy are never "
                     "guessed (they can silently swap day and month). Re-run with --date-format, "
                     "e.g. --date-format '%d/%m/%Y %H:%M:%S'")


def to_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def to_float(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


# GSM Timing Advance: each unit = one bit period (~3.69us) = ~553.5m one-way
# propagation distance (3GPP TS 45.010 / TS 04.08). Deliberately GSM-only: LTE/UMTS
# use different TA granularity that has not been verified here, so it is not guessed.
GSM_TA_METRES = 553.5


def ta_ring_m(radio, ta):
    """Distance band (inner_m, outer_m) from the serving tower implied by a GSM
    Timing Advance value. Returns None if not GSM or ta is out of range."""
    if ta is None or (radio or "").strip().lower() not in ("gsm", "2g", "gprs", "edge", ""):
        return None
    if not (0 <= ta <= 63):
        return None
    return (max(0.0, (ta - 0.5) * GSM_TA_METRES), (ta + 0.5) * GSM_TA_METRES)


UNWIREDLABS_CACHE = {}


def query_unwiredlabs(cells):
    """Multi-cell (or single-cell) location fix via Unwired Labs LocationAPI.
    `cells` is a list of dicts with radio/mcc/mnc/lac/cid and optionally signal/ta -
    the first is treated as the serving cell, the rest as neighbours (max 7 used).
    Returns (lat, lon, accuracy_m, note) on success, or (None, None, None, reason).
    Results are cached for the run (by cell-ID signature) to limit paid/free-tier
    API usage - see https://docs.unwiredlabs.com/docs/geolocation/request."""
    key = os.getenv("UNWIREDLABS_API_KEY")
    if not key:
        return None, None, None, "no UNWIREDLABS_API_KEY set"
    if requests is None:
        return None, None, None, "the 'requests' package is not installed (pip install requests)"
    sig = tuple((c.get("radio"), c.get("mcc"), c.get("mnc"), c.get("lac"), c.get("cid")) for c in cells[:7])
    if sig in UNWIREDLABS_CACHE:
        return UNWIREDLABS_CACHE[sig]

    region = os.getenv("UNWIREDLABS_REGION", "us1")
    body = {"token": key, "address": 0,
            "cells": [{k: v for k, v in c.items() if v is not None} for c in cells[:7]]}
    try:
        resp = requests.post(f"https://{region}.unwiredlabs.com/v2/process", json=body, timeout=15)
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        result = (None, None, None, f"request failed: {e}")
        UNWIREDLABS_CACHE[sig] = result
        return result

    if data.get("status") != "ok":
        result = (None, None, None, data.get("message", f"HTTP {resp.status_code}"))
    else:
        note = "multi-cell fix" if len(cells) > 1 else "single-cell fix"
        if data.get("fallback"):
            note += f" (fallback: {data['fallback']})"
        result = (data.get("lat"), data.get("lon"), data.get("accuracy"), note)
    UNWIREDLABS_CACHE[sig] = result
    return result


def _chain_first(first, reader):
    yield first
    for r in reader:
        yield r


def load_cell_db(needed, folder):
    """Stream OpenCellID CSV(.gz) files from `folder`, keeping only the cells in `needed`
    {(mcc,mnc,lac,cid)}. Returns ({key: info}, {key: info} approximate UMTS 16-bit matches)."""
    exact, approx = {}, {}
    if not needed:
        return exact, approx
    needed_lo = {(m, n, l, c & 0xFFFF) for (m, n, l, c) in needed}
    files = sorted(Path(folder).glob("*.csv")) + sorted(Path(folder).glob("*.csv.gz")) if Path(folder).exists() else []
    for f in files:
        try:
            with open_text(f) as fh:
                reader = csv.reader(fh)
                header = next(reader, None)
                if header is None:
                    continue
                hn = [norm_header(h) for h in header]
                if "mcc" in hn and "lat" in hn:
                    idx = {k: hn.index(k) for k in ("radio", "mcc", "net", "area", "cell", "lon", "lat", "range",
                                                    "samples", "changeable") if k in hn}
                else:                                           # headerless file in the documented column order
                    idx = {k: i for i, k in enumerate(("radio", "mcc", "net", "area", "cell", "unit", "lon", "lat",
                                                       "range", "samples", "changeable"))}
                    reader = _chain_first(header, reader)
                for row in reader:
                    try:
                        mcc, net, area, cell = (int(row[idx["mcc"]]), int(row[idx["net"]]),
                                                int(row[idx["area"]]), int(row[idx["cell"]]))
                    except (ValueError, IndexError, KeyError):
                        continue
                    key = (mcc, net, area, cell)
                    radio = row[idx["radio"]] if "radio" in idx and idx["radio"] < len(row) else ""
                    rec = None
                    if key in needed or (radio == "UMTS" and (mcc, net, area, cell & 0xFFFF) in needed_lo):
                        try:
                            rec = {"lat": float(row[idx["lat"]]), "lon": float(row[idx["lon"]]),
                                   "range": to_int(row[idx["range"]]) if "range" in idx else None,
                                   "samples": to_int(row[idx["samples"]]) if "samples" in idx else None,
                                   "exact_position": (row[idx["changeable"]].strip() == "0") if "changeable" in idx else False}
                        except (ValueError, IndexError):
                            rec = None
                    if rec is None:
                        continue
                    if key in needed:
                        if key not in exact or (rec["samples"] or 0) > (exact[key]["samples"] or 0):
                            exact[key] = rec
                    else:
                        k2 = (mcc, net, area, cell & 0xFFFF)
                        if k2 not in approx or (rec["samples"] or 0) > (approx[k2]["samples"] or 0):
                            approx[k2] = rec
        except (OSError, EOFError, gzip.BadGzipFile, csv.Error):
            continue
    return exact, approx


def circle_points(lat, lon, radius_m, n=36):
    pts = []
    for i in range(n + 1):
        brg = 2 * math.pi * i / n
        d = radius_m / 6371000.0
        la1, lo1 = math.radians(lat), math.radians(lon)
        la2 = math.asin(math.sin(la1) * math.cos(d) + math.cos(la1) * math.sin(d) * math.cos(brg))
        lo2 = lo1 + math.atan2(math.sin(brg) * math.sin(d) * math.cos(la1), math.cos(d) - math.sin(la1) * math.sin(la2))
        pts.append((math.degrees(lo2), math.degrees(la2)))
    return pts


def build_kml(events, case):
    esc = html.escape
    colours = ["ff0000ff", "ffff0000", "ff00ff00", "ff00ffff", "ffff00ff", "ffffff00"]
    nums = sorted({e["number"] for e in events})
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
           f"<name>{esc('PhoneBookLOCA cell-site analysis - ' + case)}</name>",
           "<description>Times are exactly as supplied by the operator (time zone not converted). "
           "A cell-site record shows the serving tower, not the exact handset position.</description>"]
    for i, n in enumerate(nums):
        c = colours[i % len(colours)]
        out.append(f'<Style id="s{i}"><IconStyle><color>{c}</color></IconStyle><LineStyle><color>{c}</color><width>2</width></LineStyle>'
                   f'<PolyStyle><color>33{c[2:]}</color></PolyStyle></Style>')
    for i, n in enumerate(nums):
        out.append(f"<Folder><name>{esc(n)}</name>")
        seen_circles = set()
        for e in (x for x in events if x["number"] == n and x["lat"] is not None):
            out.append(f"<Placemark><styleUrl>#s{i}</styleUrl><name>{esc(e['timestamp'])}</name>"
                       f"<TimeStamp><when>{esc(e['timestamp'].replace(' ', 'T'))}</when></TimeStamp>"
                       f"<description>{esc('cell ' + e['cell_key'] + ' | source ' + e['coord_source'] + ' | confidence ' + e['confidence'] + ' | radius ' + (str(e['range_m']) + ' m' if e['range_m'] else 'n/a'))}</description>"
                       f"<Point><coordinates>{e['lon']},{e['lat']},0</coordinates></Point></Placemark>")
            ck = (e["lat"], e["lon"], e["range_m"])
            if e["range_m"] and ck not in seen_circles:
                seen_circles.add(ck)
                ring = " ".join(f"{lo},{la},0" for lo, la in circle_points(e["lat"], e["lon"], e["range_m"]))
                out.append(f"<Placemark><styleUrl>#s{i}</styleUrl><name>{esc('coverage estimate ' + e['cell_key'])}</name>"
                           f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{ring}</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>")
        out.append("</Folder>")
    out.append("</Document></kml>")
    return "\n".join(out)


CELL_CAVEAT = ("A cell-site record shows which tower/sector served the handset, NOT the handset's exact position. "
               "Coverage radius ranges from hundreds of metres in dense urban areas to many kilometres in rural "
               "areas. OpenCellID positions are crowd-sourced estimates and can be stale or wrong. A Timing Advance "
               "ring narrows the distance from the tower but not the direction. An Unwired Labs multi-cell fix is "
               "more precise but still a computed estimate from a third-party coverage model, not a GPS position. "
               "For court use, rely on tower coordinates, sector azimuths and TA/signal data certified by the "
               "operator itself wherever possible. Times are shown exactly as supplied by the operator (time zone "
               "not converted).")


def cmd_towers(db, args):
    case = args.case
    files = [Path(f).expanduser() for f in args.files]
    for f in files:
        if not f.exists():
            print(red(f"File not found: {f}"))
            return 2
    hashes = {str(f): sha256_file(f) for f in files}

    # ---- read and map
    records, mapping_report, neighbor_maps = [], {}, {}
    for f in files:
        with open_text(f) as fh:
            reader = sniff_reader(fh)
            header = next(reader, None)
            if not header:
                print(red(f"{f.name}: empty file"))
                return 2
            try:
                m = map_columns(header, args.map)
            except ValueError as e:
                print(red(f"{f.name}: {e}"))
                return 2
            mapping_report[f.name] = {k: header[i] for k, i in m.items()}
            neighbor_maps[f.name] = detect_neighbor_columns(header)
            missing = [k for k in ("timestamp", "number") if k not in m]
            have_coords = "lat" in m and "lon" in m
            have_cell = "cid" in m and (("mcc" in m and "mnc" in m) or (args.mcc is not None and args.mnc is not None))
            if missing or not (have_coords or have_cell):
                print(red(f"{f.name}: cannot find the needed columns."))
                print("  Found: " + ", ".join(header))
                print("  Needed: a timestamp column, a subscriber number column, and either tower latitude/longitude "
                      "columns or cell id (+ lac, + mcc/mnc or --mcc/--mnc).")
                print("  Tell me which columns to use, e.g.  --map number=MSISDN --map timestamp=Start")
                return 2
            for lineno, row in enumerate(reader, 2):
                if not any((c or "").strip() for c in row):
                    continue
                records.append((f.name, lineno, row, m))
    if not records:
        print(red("No data rows found."))
        return 2

    # ---- timestamp format (never guess ambiguous day/month formats)
    samples = []
    for fname, lineno, row, m in records:
        if m["timestamp"] < len(row) and row[m["timestamp"]].strip():
            samples.append(row[m["timestamp"]])
        if len(samples) >= 25:
            break
    try:
        fmt = detect_time_format(samples, args.date_format)
    except ValueError as e:
        print(red(f"Timestamp problem: {e}"))
        return 2

    # ---- normalise rows
    events, bad_number, bad_time = [], 0, 0
    wanted = None
    if args.number:
        wanted, bad = parse_numbers_arg(args.number, args.region)
        if bad:
            print(red("Not valid numbers: " + ", ".join(bad)))
            return 2
    for fname, lineno, row, m in records:
        def g(key):
            i = m.get(key)
            return row[i].strip() if i is not None and i < len(row) else ""
        try:
            num = norm_number(g("number"), args.region)
        except ValueError:
            bad_number += 1
            continue
        if wanted is not None and num not in wanted:
            continue
        try:
            ts = datetime.strptime(clean_ts(g("timestamp")), fmt)
        except ValueError:
            bad_time += 1
            continue
        events.append({"number": num, "ts": ts, "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
                       "event": g("event"), "site": g("site"), "src": fname, "line": lineno,
                       "cid": to_int(g("cid")), "lac": to_int(g("lac")),
                       "mcc": to_int(g("mcc")) if "mcc" in m else args.mcc,
                       "mnc": to_int(g("mnc")) if "mnc" in m else args.mnc,
                       "lat": to_float(g("lat")), "lon": to_float(g("lon")),
                       "range_m": to_int(g("range")), "imei": re.sub(r"\D", "", g("imei")),
                       "radio": (g("radio") or "").strip().lower() or None,
                       "signal": to_int(g("signal")), "ta": to_int(g("ta")),
                       "neighbors": [n for n in (
                           {"cid": to_int(row[cols["cid"]]) if cols["cid"] < len(row) else None,
                            "lac": to_int(row[cols["lac"]]) if "lac" in cols and cols["lac"] < len(row) else None,
                            "signal": to_int(row[cols["signal"]]) if "signal" in cols and cols["signal"] < len(row) else None}
                           for cols in neighbor_maps.get(fname, {}).values()
                       ) if n["cid"] is not None]})
    if not events:
        print(red("No usable rows after filtering (check the number/time columns and --number)."))
        return 2

    # ---- THE GATE: every subscriber number in the data must be covered for cell-site data
    present = sorted({e["number"] for e in events})
    covered = gate_or_exit(db, case, "cell_site_location", present, "towers_analysis", args.only_covered)
    excluded = [n for n in present if n not in covered]
    if excluded:
        print(yellow(f"[!] --only-covered: skipping {len(excluded)} number(s) not covered by an active authorisation."))
        events = [e for e in events if e["number"] in covered]
    auth_ids = sorted({r["id"] for r in covered.values()})

    # ---- resolve tower coordinates
    for e in events:
        e["cell_key"] = "-".join(str(x) if x is not None else "?" for x in (e["mcc"], e["mnc"], e["lac"], e["cid"]))
        e.update({"coord_source": "unresolved", "confidence": "none", "match": "", "samples": None, "ta_ring_m": None})
        if e["lat"] is not None and e["lon"] is not None and not (e["lat"] == 0 and e["lon"] == 0):
            e.update({"coord_source": "operator file", "confidence": "high"})

    # Pass 1: offline OpenCellID database (free, no network, no per-lookup cost)
    need = {(e["mcc"], e["mnc"], e["lac"], e["cid"]) for e in events
            if e["coord_source"] == "unresolved" and None not in (e["mcc"], e["mnc"], e["lac"], e["cid"])}
    cell_dir = Path(os.environ.get("PHONEBOOKLOCA_CELL_DIR") or base_dir() / "cell_data").expanduser()
    exact, approx = ({}, {}) if args.no_celldb else load_cell_db(need, cell_dir)
    for e in events:
        if e["coord_source"] != "unresolved":
            continue
        key = (e["mcc"], e["mnc"], e["lac"], e["cid"])
        rec, how = exact.get(key), "exact id"
        if rec is None and None not in key:
            rec, how = approx.get((key[0], key[1], key[2], key[3] & 0xFFFF)), "partial UMTS id"
        if rec:
            conf = "low" if how != "exact id" or (rec["samples"] is not None and rec["samples"] < 3) \
                else ("medium" if rec["exact_position"] or (rec["samples"] or 0) >= 10 else "low")
            e.update({"lat": rec["lat"], "lon": rec["lon"], "range_m": e["range_m"] or rec["range"],
                      "coord_source": "OpenCellID", "confidence": conf, "match": how, "samples": rec["samples"]})

    # Pass 2: Unwired Labs (optional, needs UNWIREDLABS_API_KEY) - used for events that still
    # have no fix, AND for events with neighbour-cell data even if pass 1 already resolved the
    # serving cell alone, since a real multi-cell fix from a live coverage dataset is more
    # precise than one tower's coordinates. Identical cell signatures are queried only once
    # per run (see query_unwiredlabs). Entirely skipped if the key is not set - no behaviour
    # change for anyone not using it.
    unwired_calls = unwired_hits = 0
    if os.getenv("UNWIREDLABS_API_KEY"):
        for e in events:
            if None in (e["mcc"], e["mnc"], e["cid"]):
                continue
            if e["coord_source"] not in ("unresolved", "OpenCellID") and not e["neighbors"]:
                continue
            if e["coord_source"] == "OpenCellID" and not e["neighbors"]:
                continue   # already have a free local fix and nothing extra to gain
            serving = {"radio": e["radio"] or "gsm", "mcc": e["mcc"], "mnc": e["mnc"],
                      "lac": e["lac"], "cid": e["cid"], "signal": e["signal"], "ta": e["ta"]}
            cells = [serving] + [
                {"radio": e["radio"] or "gsm", "mcc": e["mcc"], "mnc": e["mnc"],
                 "lac": n.get("lac", e["lac"]), "cid": n["cid"], "signal": n.get("signal")}
                for n in e["neighbors"]]
            unwired_calls += 1
            lat, lon, acc, note = query_unwiredlabs(cells)
            if lat is not None:
                unwired_hits += 1
                e.update({"lat": lat, "lon": lon, "range_m": int(acc) if acc else e["range_m"],
                          "coord_source": "Unwired Labs",
                          "confidence": "high" if len(cells) > 1 and "fallback" not in note else "medium",
                          "match": note, "samples": len(cells)})
            elif e["coord_source"] == "unresolved":
                e["match"] = f"Unwired Labs: {note}"

    # Timing Advance ring: narrows the distance from an already-known tower position
    # (from the operator file or OpenCellID). Not applied to an Unwired Labs fix, which is
    # already a computed point rather than a single tower's coordinates.
    for e in events:
        if e["lat"] is not None and e["coord_source"] in ("operator file", "OpenCellID"):
            e["ta_ring_m"] = ta_ring_m(e["radio"], e["ta"])
            if e["ta_ring_m"] and e["confidence"] == "low":
                e["confidence"] = "medium"

    resolved = sum(1 for e in events if e["lat"] is not None)

    # ---- analysis
    per_number = {}
    for n in sorted(covered):
        ev = sorted((e for e in events if e["number"] == n), key=lambda x: x["ts"])
        if not ev:
            continue
        locs = Counter()
        first, last = {}, {}
        for e in ev:
            k = (round(e["lat"], 3), round(e["lon"], 3)) if e["lat"] is not None else ("cell", e["cell_key"])
            locs[k] += 1
            first.setdefault(k, e["timestamp"])
            last[k] = e["timestamp"]
        moves, flags = [], 0
        prev = None
        for e in ev:
            if prev and prev["lat"] is not None and e["lat"] is not None and (prev["lat"], prev["lon"]) != (e["lat"], e["lon"]):
                km = haversine_km(prev["lat"], prev["lon"], e["lat"], e["lon"])
                hrs = (e["ts"] - prev["ts"]).total_seconds() / 3600.0
                speed = km / hrs if hrs > 0 else None
                slow = speed is not None and speed > IMPLAUSIBLE_KMH
                flags += 1 if slow else 0
                moves.append({"from": prev["timestamp"], "to": e["timestamp"], "km": round(km, 2),
                              "kmh": round(speed, 1) if speed is not None else None, "implausible": slow})
            prev = e
        per_number[n] = {
            "events": len(ev), "first": ev[0]["timestamp"], "last": ev[-1]["timestamp"],
            "resolved": sum(1 for e in ev if e["lat"] is not None),
            "top_locations": [{"lat": k[0], "lon": k[1], "events": c, "first": first[k], "last": last[k]}
                              if k[0] != "cell" else {"cell": k[1], "events": c, "first": first[k], "last": last[k]}
                              for k, c in locs.most_common(5)],
            "implausible_moves": flags, "moves": len(moves)}

    suggestions = []
    nums = sorted(per_number)
    window = timedelta(minutes=args.window)
    for a, b in combinations(nums, 2):
        ea = sorted((e for e in events if e["number"] == a), key=lambda x: x["ts"])
        eb = sorted((e for e in events if e["number"] == b), key=lambda x: x["ts"])
        times_b = [e["ts"] for e in eb]
        hits = []
        for e in ea:
            lo, hi = bisect.bisect_left(times_b, e["ts"] - window), bisect.bisect_right(times_b, e["ts"] + window)
            for o in eb[lo:hi]:
                same = (e["cell_key"] == o["cell_key"] and "?" not in e["cell_key"]) or (
                    e["lat"] is not None and o["lat"] is not None and
                    haversine_km(e["lat"], e["lon"], o["lat"], o["lon"]) <= 1.0)
                if same:
                    hits.append((e["timestamp"], o["timestamp"]))
                    break
        if hits:
            suggestions.append({"kind": "cdr_cooccurrence", "a": a, "b": b, "count": len(hits), "samples": hits[:5]})
    imei_to_nums = defaultdict(set)
    for e in events:
        if len(e["imei"]) >= 14:
            imei_to_nums[e["imei"]].add(e["number"])
    imei_pairs = defaultdict(list)
    for imei, ns in imei_to_nums.items():
        for a, b in combinations(sorted(ns), 2):
            imei_pairs[(a, b)].append(imei)
    imei_note = None
    if imei_pairs:
        cov_imei, unc_imei, _ = coverage(db, case, "call_data_records", sorted({n for p in imei_pairs for n in p}))
        for (a, b), imeis in imei_pairs.items():
            if a in cov_imei and b in cov_imei:
                fp = db.fingerprint(case, "imei", imeis[0])
                suggestions.append({"kind": "imei_shared", "a": a, "b": b, "count": len(imeis), "fingerprint": fp})
            else:
                imei_note = ("A shared handset (IMEI) was seen across numbers, but the authorisation does not cover "
                             "'call_data_records' for them, so it is not analysed or reported.")
                db.audit("imei_analysis", case, f"{a}~{b}", None, "denied", "call_data_records not covered")

    # ---- outputs
    out_dir = base_dir() / "reports" / "legal" / safe_name(case)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"TOWERS_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    events_sorted = sorted(events, key=lambda x: (x["number"], x["ts"]))
    cols = ["number", "timestamp", "event", "cell_key", "site", "lat", "lon", "range_m", "ta_ring_inner_m",
            "ta_ring_outer_m", "coord_source", "confidence", "match", "source_file", "source_line"]
    with open(stem.with_suffix(".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for e in events_sorted:
            ring = e["ta_ring_m"] or (None, None)
            w.writerow([e["number"], e["timestamp"], e["event"], e["cell_key"], e["site"], e["lat"], e["lon"],
                        e["range_m"], round(ring[0], 1) if ring[0] is not None else "",
                        round(ring[1], 1) if ring[1] is not None else "",
                        e["coord_source"], e["confidence"], e["match"], e["src"], e["line"]])
    stem.with_suffix(".kml").write_text(build_kml(events_sorted, case), encoding="utf-8")
    summary = {"case": case, "generated": now_iso(), "tool_version": VERSION, "operator": current_user(),
               "authorisations": auth_ids, "input_files_sha256": {Path(k).name: v for k, v in hashes.items()},
               "columns_used": mapping_report, "timestamp_format": fmt, "rows_used": len(events),
               "rows_with_coordinates": resolved, "rows_unparseable_number": bad_number,
               "rows_unparseable_time": bad_time, "numbers_excluded_not_authorised": excluded,
               "numbers": per_number, "co_location_window_minutes": args.window,
               "coordinate_sources": dict(Counter(e["coord_source"] for e in events)),
               "unwired_labs": {"calls": unwired_calls, "fixes_returned": unwired_hits} if unwired_calls else None,
               "events_with_ta_ring": sum(1 for e in events if e["ta_ring_m"]),
               "evidence_suggestions": suggestions, "caveat": CELL_CAVEAT}
    stem.with_suffix(".json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    esc = html.escape
    tbl = ""
    for n, s in per_number.items():
        tops = "".join(
            f"<tr><td>{esc(str(t.get('lat', t.get('cell'))))}</td><td>{esc(str(t.get('lon', '')))}</td><td>{t['events']}</td>"
            f"<td>{esc(t['first'])}</td><td>{esc(t['last'])}</td><td>"
            + (f"<a href='https://www.google.com/maps?q={t['lat']},{t['lon']}'>map</a>" if 'lat' in t else "unresolved") + "</td></tr>"
            for t in s["top_locations"])
        n_sources = Counter(e["coord_source"] for e in events if e["number"] == n)
        n_ta = [e for e in events if e["number"] == n and e["ta_ring_m"]]
        tbl += (f"<h3>{esc(n)}</h3><p>{s['events']} events, {s['resolved']} with coordinates, {esc(s['first'])} &rarr; {esc(s['last'])}"
                f"; implausible movements flagged: {s['implausible_moves']} of {s['moves']}"
                f"; sources: {esc(', '.join(f'{k}={v}' for k, v in n_sources.items() if k != 'unresolved'))}</p>"
                + (f"<p>Timing Advance ring example ({esc(n_ta[0]['timestamp'])}): "
                   f"{n_ta[0]['ta_ring_m'][0]:.0f}m - {n_ta[0]['ta_ring_m'][1]:.0f}m from the tower</p>" if n_ta else "")
                + f"<table><tr><th>Lat</th><th>Lon</th><th>Events</th><th>First</th><th>Last</th><th>Map</th></tr>{tops}</table>")
    sug_html = "".join(f"<tr><td>{esc(x['kind'])}</td><td>{esc(x['a'])}</td><td>{esc(x['b'])}</td><td>{x['count']}</td></tr>" for x in suggestions)
    hash_html = "".join(f"<li>{esc(Path(k).name)}: {esc(v)}</li>" for k, v in hashes.items())
    page = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>Cell-site analysis</title>"
            "<style>body{font-family:'Courier New',monospace;background:#0a0014;color:#7ef9ff;padding:2em}h1{color:#ff00e6}"
            "h2,h3{color:#00f0ff}table{border-collapse:collapse;width:100%;margin-bottom:1em}th,td{border:1px solid #00f0ff55;"
            "padding:6px 10px;text-align:left;font-size:13px}th{color:#ff6bf0}a{color:#ff6bf0}"
            ".warn{color:#ffd166;border:1px solid #ffd16688;padding:10px}</style></head><body>"
            f"<h1>Cell-site analysis &mdash; case {esc(case)}</h1><p>Generated {esc(summary['generated'])} by {esc(summary['operator'])}"
            f" (pbl_legal {VERSION}); authorisation(s): {', '.join('#' + str(a) for a in auth_ids)}</p>"
            f"<p class='warn'>{esc(CELL_CAVEAT)}</p><h2>Input integrity (SHA-256)</h2><ul>{hash_html}</ul>"
            f"<p>{len(events)} rows used, {resolved} with tower coordinates; time format {esc(fmt)}.</p>"
            f"<h2>Per number</h2>{tbl}"
            + (f"<h2>Evidence suggestions</h2><table><tr><th>Kind</th><th>Number A</th><th>Number B</th><th>Count</th></tr>{sug_html}</table>" if suggestions else "")
            + "</body></html>")
    stem.with_suffix(".html").write_text(page, encoding="utf-8")
    for n in covered:
        db.audit("towers_output", case, n, covered[n]["id"], "ok",
                 f"files={','.join(Path(k).name + ':' + v[:12] for k, v in hashes.items())} rows={per_number.get(n, {}).get('events', 0)}")

    # ---- console summary
    print(bold(f"\nCell-site analysis - case {case}"))
    print(f"  Input: " + ", ".join(f"{Path(k).name} (SHA-256 {v[:16]}...)" for k, v in hashes.items()))
    print(f"  Rows used: {len(events)}   with tower coordinates: {resolved}   bad number: {bad_number}   bad time: {bad_time}")
    src_counts = Counter(e["coord_source"] for e in events)
    print("  Coordinate sources: " + ", ".join(f"{k}={v}" for k, v in src_counts.items() if k != "unresolved"))
    if unwired_calls:
        print(f"  Unwired Labs: {unwired_hits}/{unwired_calls} lookup(s) returned a fix"
              + (f" ({src_counts.get('Unwired Labs', 0)} event(s) now using a multi-cell/API fix)" if unwired_hits else ""))
    ta_count = sum(1 for e in events if e["ta_ring_m"])
    if ta_count:
        print(f"  Timing Advance: {ta_count} event(s) narrowed to a distance ring from the tower (GSM only)")
    if not resolved:
        print(yellow("  [!] No tower coordinates could be resolved. Provide latitude/longitude columns, or put the OpenCellID "
                     f"database file(s) in {cell_dir} (see the README)."))
    for n, s in per_number.items():
        print(f"\n  {n}: {s['events']} events, {s['resolved']} located, {s['first']} -> {s['last']}"
              + (red(f", {s['implausible_moves']} implausible movement(s) flagged") if s["implausible_moves"] else ""))
        for t in s["top_locations"][:3]:
            where = f"{t['lat']}, {t['lon']}" if "lat" in t else f"cell {t['cell']} (unresolved)"
            print(f"      {t['events']:>4} x {where}   ({t['first']} .. {t['last']})")
        ta_examples = [e for e in events if e["number"] == n and e["ta_ring_m"]][:1]
        for e in ta_examples:
            ring = e["ta_ring_m"]
            print(f"      Timing Advance ring at {e['timestamp']}: {ring[0]:.0f}m - {ring[1]:.0f}m from the tower")
    print(yellow("\n  " + CELL_CAVEAT))
    for x in suggestions:
        detail = f"{x['count']} co-location window(s)" if x["kind"] == "cdr_cooccurrence" else "same handset"
        print(cyan(f"\n  Evidence suggestion: {x['kind']}  {x['a']} <-> {x['b']}  ({detail})"))
    if imei_note:
        print(yellow("  " + imei_note))
    for x in suggestions:
        if not (args.record or ask_yes_no(f"  Record '{x['kind']}' evidence for {x['a']} <-> {x['b']}?", False)):
            continue
        first = files[0]
        try:
            if x["kind"] == "cdr_cooccurrence":
                weight = min(0.60, 0.15 + 0.05 * x["count"])
                ref = (f"{first.name} sha256:{hashes[str(first)][:12]}; {x['count']} windows; "
                       f"e.g. {x['samples'][0][0]}")
                record_evidence(db, case, x["a"], x["b"], x["kind"], ref, None,
                                f"{x['count']} co-location windows within {args.window} min", weight=weight)
            else:
                ref = f"{first.name} sha256:{hashes[str(first)][:12]}; IMEI fingerprint {x['fingerprint'][:12]}"
                record_evidence(db, case, x["a"], x["b"], x["kind"], ref, x["fingerprint"],
                                "same IMEI seen with both numbers")
            print(green("  [+] Recorded."))
        except AuthorisationError as e:
            print(red("  [X] " + str(e)))
    for ext in (".csv", ".kml", ".html", ".json"):
        print(green(f"[+] Saved: {stem.with_suffix(ext)}"))
    print("    Open the .kml in Google Earth (time slider + coverage circles) or QGIS.\n")
    return 0


# ------------------------------------------------------------------------------------ CLI

def build_parser():
    p = argparse.ArgumentParser(
        description=f"PhoneBookLOCA legal evidence module v{VERSION} - gated, audit-logged",
        prog="pbl_legal.py")
    p.add_argument("--region", default=DEFAULT_REGION, help="default region for local-format numbers (default ZA)")
    p.add_argument("--version", action="version", version=f"pbl_legal {VERSION}")
    sub = p.add_subparsers(dest="cmd")  # not required: no command -> interactive menu

    a = sub.add_parser("auth", help="manage legal authorisations").add_subparsers(dest="auth_cmd", required=True)
    add = a.add_parser("add", help="register a legal authorisation")
    for flag in ("case", "type", "reference", "authority", "issued-to", "issued", "purposes", "name", "doc", "numbers-file"):
        add.add_argument(f"--{flag}")
    add.add_argument("--expires", help="expiry date YYYY-MM-DD ('' for none)")
    add.add_argument("--numbers", nargs="*", help="numbers covered")
    add.add_argument("--no-doc", action="store_true", help="register without a scanned document (not recommended)")
    add.add_argument("--i-confirm", action="store_true", help="skip typing the attestation (scripted use)")
    a.add_parser("list", help="list authorisations").add_argument("--case")
    a.add_parser("show", help="show one authorisation").add_argument("id", type=int)
    rv = a.add_parser("revoke", help="revoke an authorisation")
    rv.add_argument("id", type=int)
    rv.add_argument("--reason")
    vf = a.add_parser("verify", help="second-person verification (two-person rule)")
    vf.add_argument("id", type=int)
    vf.add_argument("--i-confirm", action="store_true")
    ck = a.add_parser("check", help="dry-run the gate")
    ck.add_argument("--case", required=True)
    ck.add_argument("--purpose", required=True, choices=list(PURPOSES))
    ck.add_argument("--number", nargs="+", required=True)

    au = sub.add_parser("audit", help="audit log").add_subparsers(dest="audit_cmd", required=True)
    sh = au.add_parser("show", help="show recent entries")
    sh.add_argument("--case")
    sh.add_argument("--last", type=int, default=25)
    au.add_parser("verify", help="verify the hash chain")

    r = sub.add_parser("rica", help="RICA workflow").add_subparsers(dest="rica_cmd", required=True)
    for name in ("request", "record", "status"):
        sp = r.add_parser(name)
        sp.add_argument("number")
        sp.add_argument("--case", required=True)
        if name == "record":
            sp.add_argument("--status", choices=["registered", "not_registered", "inconclusive"])
            sp.add_argument("--reg-date")
            sp.add_argument("--id-kind", choices=["sa_id", "passport", "company_reg", "other", "none"])
            sp.add_argument("--ref")
            sp.add_argument("--doc", help="operator response document (hashed, not copied)")
            sp.add_argument("--note")

    l = sub.add_parser("link", help="same-entity evidence").add_subparsers(dest="link_cmd", required=True)
    la = l.add_parser("add")
    la.add_argument("number_a")
    la.add_argument("number_b")
    la.add_argument("--case", required=True)
    la.add_argument("--kind", required=True, choices=list(KINDS))
    la.add_argument("--source")
    la.add_argument("--note")
    la.add_argument("--quality", choices=list(QUALITY), default="medium")
    la.add_argument("--strength", type=float, help="analyst_observation only (0.05-0.40)")
    ls = l.add_parser("suggest")
    ls.add_argument("numbers", nargs="+")
    ls.add_argument("--case", required=True)
    ls.add_argument("--yes", action="store_true", help="record every proposal without asking")
    lw = l.add_parser("show")
    lw.add_argument("number_a")
    lw.add_argument("number_b")
    lw.add_argument("--case", required=True)
    lr = l.add_parser("report")
    lr.add_argument("--case", required=True)
    lr.add_argument("--format", choices=["md", "html", "json", "all"], default="all")

    t = sub.add_parser("towers", help="cell-site analysis of operator records")
    t.add_argument("files", nargs="+", help="operator CSV file(s) (.csv or .csv.gz)")
    t.add_argument("--case", required=True)
    t.add_argument("--number", nargs="+", help="restrict to these subscriber numbers")
    t.add_argument("--only-covered", action="store_true", help="skip numbers not covered instead of refusing")
    t.add_argument("--date-format", help="strptime format, e.g. '%%d/%%m/%%Y %%H:%%M:%%S'")
    t.add_argument("--map", action="append", metavar="FIELD=COLUMN",
                   help="override column detection; also accepts radio/signal/ta, e.g. --map ta=TA_Value")
    t.add_argument("--mcc", type=int, help="MCC when the file has no mcc column (South Africa = 655)")
    t.add_argument("--mnc", type=int, help="MNC when the file has no mnc column")
    t.add_argument("--window", type=int, default=15, help="co-location window in minutes (default 15)")
    t.add_argument("--no-celldb", action="store_true", help="do not use the local OpenCellID database")
    t.add_argument("--record", action="store_true", help="record all evidence suggestions without asking")
    return p


# ------------------------------------------------------------------ dispatch

def dispatch(db, args):
    """Run one already-parsed command (shared by the one-shot CLI and the
    interactive menu, so both ways of calling a command behave identically)."""
    try:
        if args.cmd == "auth":
            return {"add": cmd_auth_add, "list": cmd_auth_list, "show": cmd_auth_show, "revoke": cmd_auth_revoke,
                    "verify": cmd_auth_verify, "check": cmd_auth_check}[args.auth_cmd](db, args)
        if args.cmd == "audit":
            return cmd_audit(db, args)
        if args.cmd == "rica":
            return cmd_rica(db, args)
        if args.cmd == "link":
            return cmd_link(db, args)
        if args.cmd == "towers":
            return cmd_towers(db, args)
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    return 0


# -------------------------------------------------------------- interactive menu

def banner():
    width = 56
    top = "+" + "-" * (width - 2) + "+"
    title = ("|  PhoneBookLOCA Legal Evidence Module v" + VERSION).ljust(width - 1) + "|"
    sub = "|  Gated - Audit-Logged - Authorised Use Only".ljust(width - 1) + "|"
    print()
    print(cyan(top))
    print(cyan(title))
    print(cyan(sub))
    print(cyan(top))
    print(yellow("\nCreated by: DezTheJackal\n"))


def show_help():
    print("""
Commands (same ones work from the shell as 'python3 pbl_legal.py <command>'):

  auth add                                  - register a legal authorisation (prompts for details)
  auth list [--case CASE]                   - list authorisations
  auth show <id>                            - show one authorisation
  auth revoke <id> [--reason TEXT]          - revoke an authorisation
  auth verify <id>                          - second-person verification (two-person rule)
  auth check --case CASE --purpose P --number N [N...]   - dry-run the gate, nothing is recorded

  audit show [--case CASE] [--last N]       - show recent audit log entries (default last 25)
  audit verify                              - verify the tamper-evident hash chain

  rica request <number> --case CASE         - prepare a subscriber-info request worksheet
  rica record <number> --case CASE          - log what the operator sent back (prompts for details)
  rica status <number> --case CASE          - show RICA records on file for a number

  link add <a> <b> --case CASE --kind KIND  - record same-entity evidence
  link suggest <numbers...> --case CASE     - scan your breach_data/ for same-entity leads
  link show <a> <b> --case CASE             - indicator score for a pair
  link report --case CASE [--format FMT]    - full same-entity report (md/html/json/all)

  towers <file> --case CASE                 - cell-site analysis of an operator CDR file

  help                                      - show this
  quit                                      - exit

Purposes (for 'auth add'/'auth check'): subscriber_info, call_data_records, cell_site_location
Evidence kinds (for 'link add'): rica_same_subscriber, imei_shared, cdr_cooccurrence,
  breach_same_row, breach_shared_identifier, messaging_profile_match, analyst_observation
""")


def interactive_menu(db, default_region=DEFAULT_REGION):
    banner()
    print("Type a command (auth / audit / rica / link / towers), 'help', or 'quit'.\n")
    parser = build_parser()
    while True:
        try:
            line = input(cyan("Legal> ")).strip()
        except EOFError:
            print("\n\nGoodbye!\n")
            break
        except KeyboardInterrupt:
            print("\n\nGoodbye!\n")
            break

        if not line:
            continue
        low = line.lower()
        if low in ("quit", "exit", "q"):
            print("\nGoodbye!\n")
            break
        if low in ("help", "?"):
            show_help()
            continue

        try:
            tokens = shlex.split(line)
        except ValueError as e:
            print(red(f"[!] Could not parse that line: {e}"))
            continue
        try:
            args = parser.parse_args(tokens)
        except SystemExit:
            continue  # argparse already printed its own usage/error for this line
        if args.cmd is None:
            print(yellow("[!] Type a command (auth / audit / rica / link / towers), 'help', or 'quit'."))
            continue
        if "--region" not in tokens:
            args.region = default_region

        try:
            rc = dispatch(db, args)
            if rc:
                print(yellow(f"[i] Command exited with status {rc}"))
        except KeyboardInterrupt:
            print("\n[!] Interrupted.\n")
        print()


def main(argv=None):
    args = build_parser().parse_args(argv)
    db = LegalDB()
    if args.cmd is None:
        interactive_menu(db, args.region)
        return 0
    return dispatch(db, args)


if __name__ == "__main__":
    sys.exit(main())
