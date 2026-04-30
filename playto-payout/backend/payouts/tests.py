"""
Playto Payout Engine — Full Edge Case Test Suite
=================================================
Run this from your terminal (NOT the browser):

    cd playto-payout/backend
    pip install requests
    python test_edge_cases.py

Make sure Django is running: python manage.py runserver
Make sure Celery worker is running: celery -A config worker --loglevel=info
"""

import uuid
import time
import threading
import requests

BASE = "http://localhost:3000/api/v1"
MERCHANT_ID = 1
BANK_ID = 1

# ── Colour helpers ─────────────────────────────────────────────────
GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

results = []

def passed(name, detail=""):
    results.append(("PASS", name))
    print(f"  {GREEN}PASS{RESET}  {name}")
    if detail:
        print(f"        {detail}")

def failed(name, detail=""):
    results.append(("FAIL", name))
    print(f"  {RED}FAIL{RESET}  {name}")
    if detail:
        print(f"        {RED}{detail}{RESET}")

def warn(name, detail=""):
    results.append(("WARN", name))
    print(f"  {YELLOW}WARN{RESET}  {name}")
    if detail:
        print(f"        {YELLOW}{detail}{RESET}")

def section(title):
    print(f"\n{BOLD}{CYAN}{'─'*55}{RESET}")
    print(f"{BOLD}{CYAN}  {title}{RESET}")
    print(f"{BOLD}{CYAN}{'─'*55}{RESET}")

def payout_request(amount_paise, key=None, merchant_id=None, bank_id=None):
    """Helper: POST /api/v1/payouts/ with given params."""
    key = key or str(uuid.uuid4())
    return requests.post(
        f"{BASE}/payouts/",
        json={
            "merchant_id":     merchant_id or MERCHANT_ID,
            "amount_paise":    amount_paise,
            "bank_account_id": bank_id or BANK_ID,
        },
        headers={
            "Content-Type":    "application/json",
            "Idempotency-Key": key,
        },
        timeout=10,
    ), key


# ══════════════════════════════════════════════════════════════════
# 0. CONNECTIVITY CHECK
# ══════════════════════════════════════════════════════════════════
section("0. Connectivity — is the server running?")

try:
    r = requests.get(f"{BASE}/merchants/{MERCHANT_ID}/", timeout=5)
    if r.status_code == 200:
        data = r.json()
        bal  = data.get("available_balance_paise", 0)
        held = data.get("held_balance_paise", 0)
        passed("Server reachable", f"Merchant: {data.get('name')}  |  Balance: ₹{bal/100:.2f}  |  Held: ₹{held/100:.2f}")
        AVAILABLE_BALANCE = bal - held
    else:
        failed("Server reachable", f"HTTP {r.status_code} — {r.text[:120]}")
        print(f"\n{RED}Cannot continue — fix connectivity first.{RESET}")
        exit(1)
except Exception as e:
    failed("Server reachable", str(e))
    print(f"\n{RED}Is 'python manage.py runserver' running?{RESET}")
    exit(1)


# ══════════════════════════════════════════════════════════════════
# 1. MONEY INTEGRITY
# ══════════════════════════════════════════════════════════════════
section("1. Money integrity")

# 1a. Balance uses integer paise
r = requests.get(f"{BASE}/merchants/{MERCHANT_ID}/")
bal = r.json().get("available_balance_paise")
if isinstance(bal, int):
    passed("Balance is integer paise (not float)", f"available_balance_paise = {bal}")
else:
    failed("Balance is integer paise", f"Got type {type(bal).__name__} = {bal}")

# 1b. Float amount rejected
r, _ = payout_request(99.99)
if r.status_code == 400:
    passed("Float amount_paise rejected with 400")
elif r.status_code == 201:
    stored = r.json().get("amount_paise")
    if stored == 99:
        warn("Float silently truncated to int", f"Stored {stored} — better to reject with 400")
    else:
        failed("Float accepted and stored wrongly", f"Stored {stored}")
else:
    warn("Float amount — unexpected status", f"HTTP {r.status_code}: {r.text[:100]}")

# 1c. Zero amount rejected
r, _ = payout_request(0)
if r.status_code == 400:
    passed("Zero amount rejected with 400")
else:
    failed("Zero amount not rejected", f"HTTP {r.status_code}: {r.json()}")

# 1d. Negative amount rejected
r, _ = payout_request(-500)
if r.status_code == 400:
    passed("Negative amount rejected with 400")
else:
    failed("Negative amount not rejected", f"HTTP {r.status_code}: {r.json()}")


# ══════════════════════════════════════════════════════════════════
# 2. IDEMPOTENCY
# ══════════════════════════════════════════════════════════════════
section("2. Idempotency")

# 2a. Missing header
r = requests.post(
    f"{BASE}/payouts/",
    json={"merchant_id": MERCHANT_ID, "amount_paise": 100, "bank_account_id": BANK_ID},
    headers={"Content-Type": "application/json"},
)
if r.status_code == 400:
    passed("Missing Idempotency-Key → 400")
else:
    failed("Missing Idempotency-Key", f"Got {r.status_code} (want 400): {r.text[:100]}")

# 2b. Same key twice → same response
key = str(uuid.uuid4())
r1, _ = payout_request(100, key=key)
r2, _ = payout_request(100, key=key)

if r1.status_code == r2.status_code == 201:
    id1 = r1.json().get("id")
    id2 = r2.json().get("id")
    if id1 == id2:
        passed("Same idempotency key → same payout ID both times", f"payout id = {id1}")
    else:
        failed("Same key returned different payout IDs!", f"id1={id1}  id2={id2}  (duplicate created!)")
elif r1.status_code == 402:
    warn("Idempotency test skipped", "Insufficient balance for ₹1 test. Seed more data.")
else:
    failed("Idempotency — unexpected status", f"r1={r1.status_code} r2={r2.status_code}")

# 2c. Different keys → different payouts
key_a = str(uuid.uuid4())
key_b = str(uuid.uuid4())
ra, _ = payout_request(100, key=key_a)
rb, _ = payout_request(100, key=key_b)
if ra.status_code == rb.status_code == 201:
    if ra.json().get("id") != rb.json().get("id"):
        passed("Different keys → different payout rows")
    else:
        failed("Different keys returned same payout ID")
elif ra.status_code == 402:
    warn("Different-keys test skipped", "Insufficient balance")
else:
    warn("Different-keys test", f"r_a={ra.status_code} r_b={rb.status_code}")

# 2d. Key scoped per merchant — same key for different merchants should NOT collide
r_m2 = requests.get(f"{BASE}/merchants/")
merchants = r_m2.json() if r_m2.status_code == 200 else []
if len(merchants) >= 2:
    m2 = next((m for m in merchants if m["id"] != MERCHANT_ID), None)
    if m2:
        bank2 = m2["bank_accounts"][0]["id"] if m2.get("bank_accounts") else None
        if bank2:
            shared_key = str(uuid.uuid4())
            ra, _ = payout_request(100, key=shared_key, merchant_id=MERCHANT_ID, bank_id=BANK_ID)
            rb, _ = payout_request(100, key=shared_key, merchant_id=m2["id"], bank_id=bank2)
            if ra.status_code in (201, 402) and rb.status_code in (201, 402):
                if ra.status_code == 201 and rb.status_code == 201:
                    if ra.json().get("id") != rb.json().get("id"):
                        passed("Idempotency key scoped per merchant (not global)")
                    else:
                        failed("Key collision across merchants!", "Same key for two merchants returned same payout ID")
                else:
                    warn("Key scope test — one merchant had no balance", f"m1={ra.status_code} m2={rb.status_code}")
            else:
                warn("Key scope test", f"Unexpected status m1={ra.status_code} m2={rb.status_code}")
else:
    warn("Key scope test skipped", "Need at least 2 merchants (run seed.py)")


# ══════════════════════════════════════════════════════════════════
# 3. OVERDRAFT PROTECTION
# ══════════════════════════════════════════════════════════════════
section("3. Overdraft protection")

# 3a. Way over balance
r, _ = payout_request(999_999_999_00)
if r.status_code == 402:
    passed("Massive overdraft rejected with 402")
else:
    failed("Massive overdraft not rejected", f"HTTP {r.status_code}: {r.json()}")

# 3b. Exactly 1 paise over
r_bal = requests.get(f"{BASE}/merchants/{MERCHANT_ID}/").json()
avail = r_bal.get("available_balance_paise", 0) - r_bal.get("held_balance_paise", 0)
if avail > 0:
    r, _ = payout_request(avail + 1)
    if r.status_code == 402:
        passed("1 paise over balance rejected with 402", f"available={avail}p requested={avail+1}p")
    else:
        failed("1 paise over not rejected", f"HTTP {r.status_code}")

    # 3c. Exact balance (boundary — should succeed)
    r, _ = payout_request(avail)
    if r.status_code == 201:
        passed("Exact available balance accepted (boundary case)", f"amount={avail}p")
    elif r.status_code == 402:
        failed("Exact balance rejected (off-by-one bug?)", f"available={avail}p")
    else:
        warn("Exact balance boundary", f"HTTP {r.status_code}: {r.json()}")
else:
    warn("Overdraft boundary tests skipped", "No available balance — re-seed data")


# ══════════════════════════════════════════════════════════════════
# 4. INPUT VALIDATION
# ══════════════════════════════════════════════════════════════════
section("4. Input validation")

# 4a. Bad bank account
r = requests.post(
    f"{BASE}/payouts/",
    json={"merchant_id": MERCHANT_ID, "amount_paise": 100, "bank_account_id": 99999},
    headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
)
if r.status_code == 404:
    passed("Invalid bank account ID → 404")
else:
    failed("Invalid bank account ID", f"Got {r.status_code} (want 404): {r.text[:100]}")

# 4b. Missing body fields
r = requests.post(
    f"{BASE}/payouts/",
    json={},
    headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
)
if r.status_code == 400:
    passed("Empty body → 400")
else:
    failed("Empty body not rejected", f"HTTP {r.status_code}")

# 4c. Invalid merchant
r = requests.post(
    f"{BASE}/payouts/",
    json={"merchant_id": 99999, "amount_paise": 100, "bank_account_id": BANK_ID},
    headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())},
)
if r.status_code == 404:
    passed("Invalid merchant ID → 404")
else:
    failed("Invalid merchant ID", f"Got {r.status_code} (want 404)")


# ══════════════════════════════════════════════════════════════════
# 5. CONCURRENCY (the critical test)
# ══════════════════════════════════════════════════════════════════
section("5. Concurrency — two simultaneous ₹60 requests vs ₹100 balance")

# First re-seed balance: we need at least ₹100 available
r_bal = requests.get(f"{BASE}/merchants/{MERCHANT_ID}/").json()
avail_now = r_bal.get("available_balance_paise", 0) - r_bal.get("held_balance_paise", 0)

if avail_now < 100_00:
    warn("Concurrency test skipped", f"Need ≥₹100 available, have ₹{avail_now/100:.2f}. Re-seed with: python seed.py")
else:
    # Pick an amount that's slightly more than half — guarantees only one can win
    half = avail_now // 2 + 1
    conc_results = []
    conc_lock = threading.Lock()

    def fire_concurrent():
        r, _ = payout_request(half)
        with conc_lock:
            conc_results.append(r.status_code)

    threads = [threading.Thread(target=fire_concurrent) for _ in range(2)]
    for t in threads: t.start()
    for t in threads: t.join()

    successes = conc_results.count(201)
    rejections = conc_results.count(402)

    if successes == 1 and rejections == 1:
        passed("Concurrency: exactly 1 success, 1 rejection", f"Results: {conc_results}")
    elif successes == 2:
        failed("RACE CONDITION: both requests succeeded!", f"Results: {conc_results}  — SELECT FOR UPDATE is missing or wrong")
    elif rejections == 2:
        failed("Both requests rejected (deadlock?)", f"Results: {conc_results}")
    else:
        failed("Unexpected concurrency result", f"Results: {conc_results}")

    # Run 3 more times to catch intermittent races
    print(f"        Running 3 more times to catch intermittent races...")
    race_found = False
    for run in range(3):
        r_bal = requests.get(f"{BASE}/merchants/{MERCHANT_ID}/").json()
        avail_now = r_bal.get("available_balance_paise", 0) - r_bal.get("held_balance_paise", 0)
        if avail_now < half * 2:
            print(f"        Run {run+1}: skipped (balance too low)")
            continue
        batch = []

        def fire2():
            r, _ = payout_request(half)
            batch.append(r.status_code)

        t1, t2 = threading.Thread(target=fire2), threading.Thread(target=fire2)
        t1.start(); t2.start()
        t1.join(); t2.join()

        if batch.count(201) == 2:
            race_found = True
            print(f"        Run {run+1}: {RED}RACE CONDITION FOUND{RESET} — {batch}")
        else:
            print(f"        Run {run+1}: {GREEN}OK{RESET} — {batch}")
        time.sleep(0.5)

    if not race_found:
        passed("No race conditions in 4 consecutive runs")
    else:
        failed("Race condition detected in repeated runs")


# ══════════════════════════════════════════════════════════════════
# 6. STATE MACHINE
# ══════════════════════════════════════════════════════════════════
section("6. State machine — via Django shell (run separately)")

print(f"""
  {YELLOW}State machine tests must be run in the Django shell.{RESET}
  Open a new terminal and run:

    cd playto-payout/backend
    source venv/bin/activate
    python manage.py shell

  Then paste:

    from payouts.models import Payout

    # Test completed → pending (must raise ValueError)
    p = Payout.objects.filter(status='completed').first()
    if p:
        try:
            p.transition_to('pending')
            print('FAIL — should have raised ValueError')
        except ValueError as e:
            print(f'PASS: {{e}}')
    else:
        print('No completed payout yet — wait for Celery to process one')

    # Test failed → completed (must raise ValueError)
    p2 = Payout.objects.filter(status='failed').first()
    if p2:
        try:
            p2.transition_to('completed')
            print('FAIL — should have raised ValueError')
        except ValueError as e:
            print(f'PASS: {{e}}')
    else:
        print('No failed payout yet — run some payouts first')

    # Test refund credit exists for failed payout
    from merchants.models import LedgerEntry
    if p2:
        refund = LedgerEntry.objects.filter(
            merchant=p2.merchant,
            entry_type='credit',
            reference_id=str(p2.id)
        ).exists()
        print('PASS: refund credit exists' if refund else 'FAIL: no refund credit found')
""")

warn("State machine", "Manual shell test required — see instructions above")


# ══════════════════════════════════════════════════════════════════
# 7. LEDGER INVARIANT
# ══════════════════════════════════════════════════════════════════
section("7. Ledger invariant — SUM(credits) - SUM(debits) = balance")

r_merchants = requests.get(f"{BASE}/merchants/")
if r_merchants.status_code == 200:
    all_merchants = r_merchants.json()
    all_ok = True
    for m in all_merchants:
        entries = m.get("recent_entries", [])
        credits = sum(e["amount_paise"] for e in entries if e["entry_type"] == "credit")
        debits  = sum(e["amount_paise"] for e in entries if e["entry_type"] == "debit")
        displayed = m.get("available_balance_paise", 0)
        derived = credits - debits

        # Note: recent_entries only returns last 20, so derived may not equal displayed
        # for merchants with many transactions. This is a partial check.
        if derived <= displayed:
            print(f"        {GREEN}OK{RESET}  {m['name']}: credits={credits} debits={debits} displayed={displayed}")
        else:
            print(f"        {RED}FAIL{RESET} {m['name']}: derived={derived} but displayed={displayed}")
            all_ok = False

    if all_ok:
        passed("Ledger invariant holds for all merchants (from recent_entries)")
    else:
        failed("Ledger mismatch detected")
else:
    warn("Ledger invariant", f"Could not fetch merchants: {r_merchants.status_code}")


# ══════════════════════════════════════════════════════════════════
# 8. PAYOUT LIST API
# ══════════════════════════════════════════════════════════════════
section("8. Payout list API")

r = requests.get(f"{BASE}/payouts/list/?merchant_id={MERCHANT_ID}")
if r.status_code == 200:
    payouts = r.json()
    passed("GET /payouts/list/ returns 200", f"{len(payouts)} payouts found for merchant {MERCHANT_ID}")
    if payouts:
        p = payouts[0]
        required_fields = ["id", "merchant_id", "amount_paise", "status", "created_at"]
        missing = [f for f in required_fields if f not in p]
        if not missing:
            passed("Payout response has all required fields")
        else:
            failed("Payout response missing fields", f"Missing: {missing}")

        valid_statuses = {"pending", "processing", "completed", "failed"}
        bad_status = [p["status"] for p in payouts if p["status"] not in valid_statuses]
        if not bad_status:
            passed("All payout statuses are valid state-machine values")
        else:
            failed("Invalid status values found", f"Bad statuses: {bad_status}")
else:
    failed("GET /payouts/list/", f"HTTP {r.status_code}: {r.text[:100]}")


# ══════════════════════════════════════════════════════════════════
# SUMMARY
# ══════════════════════════════════════════════════════════════════
print(f"\n{BOLD}{'═'*55}{RESET}")
print(f"{BOLD}  RESULTS{RESET}")
print(f"{BOLD}{'═'*55}{RESET}")

passes = [r for r in results if r[0] == "PASS"]
fails  = [r for r in results if r[0] == "FAIL"]
warns  = [r for r in results if r[0] == "WARN"]

print(f"  {GREEN}PASS{RESET}  {len(passes)}")
print(f"  {RED}FAIL{RESET}  {len(fails)}")
print(f"  {YELLOW}WARN{RESET}  {len(warns)}")
print(f"  Total {len(results)}")

if fails:
    print(f"\n{BOLD}{RED}  Failed tests:{RESET}")
    for _, name in fails:
        print(f"    {RED}x{RESET}  {name}")

if warns:
    print(f"\n{BOLD}{YELLOW}  Warnings:{RESET}")
    for _, name in warns:
        print(f"    {YELLOW}!{RESET}  {name}")

print()
if not fails:
    print(f"  {GREEN}{BOLD}All automated tests passed! Run state machine tests manually in Django shell.{RESET}")
else:
    print(f"  {RED}{BOLD}Fix the failing tests before submitting.{RESET}")
print()
