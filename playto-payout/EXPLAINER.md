# EXPLAINER.md — Playto Payout Engine

## 1. The Ledger

**Balance calculation query:**

```python
result = obj.ledger_entries.aggregate(
    total_credits=Sum('amount_paise', filter=Q(entry_type='credit')),
    total_debits=Sum('amount_paise',  filter=Q(entry_type='debit'))
)
credits = result['total_credits'] or 0
debits  = result['total_debits']  or 0
return credits - debits
```

This translates to a single SQL:
```sql
SELECT
  SUM(amount_paise) FILTER (WHERE entry_type = 'credit') AS total_credits,
  SUM(amount_paise) FILTER (WHERE entry_type = 'debit')  AS total_debits
FROM merchants_ledgerentry
WHERE merchant_id = %s;
```

**Why this model?**
- Every credit and debit is an immutable row — nothing is ever updated or deleted. This gives a complete audit trail.
- Balance is always derived (never stored). The invariant `SUM(credits) - SUM(debits) = balance` holds by construction.
- `amount_paise` is always a positive `BigIntegerField`. The entry_type field (`credit`/`debit`) determines direction. This avoids signed-integer confusion.
- No FloatField. No DecimalField. Paise as integers = exact arithmetic, no floating-point rounding.
- All aggregation happens at the DB level — we never fetch rows to Python and sum them there.

---

## 2. The Lock

**Exact code:**

```python
with transaction.atomic():
    credits_debits = (
        LedgerEntry.objects
        .select_for_update()          # <── THE LOCK
        .filter(merchant=merchant)
        .aggregate(
            total_credits=Sum('amount_paise', filter=Q(entry_type='credit')),
            total_debits=Sum('amount_paise',  filter=Q(entry_type='debit'))
        )
    )
    held = (
        Payout.objects
        .select_for_update()
        .filter(merchant=merchant, status__in=['pending', 'processing'])
        .aggregate(total=Sum('amount_paise'))['total'] or 0
    )

    available = (credits - debits) - held

    if available < amount_paise:
        # reject
    else:
        payout = Payout.objects.create(...)
        LedgerEntry.objects.create(entry_type='debit', ...)
```

**Database primitive: PostgreSQL `SELECT FOR UPDATE`**

`select_for_update()` issues a `SELECT ... FOR UPDATE` SQL statement. This acquires a row-level exclusive lock on all matching rows for the duration of the transaction. Any other transaction that tries to read those rows with `FOR UPDATE` (or write to them) will block until the first transaction commits or rolls back.

This means:
- Transaction A reads balance = ₹100, holds the lock.
- Transaction B tries to read the same rows — **blocks** at the DB level.
- Transaction A creates the payout, writes the debit ledger entry, commits.
- Transaction B unblocks, reads the updated balance (₹40), finds insufficient funds, rejects.

No Python-level locking. No application-level mutex. The database guarantees the serialization.

---

## 3. The Idempotency

**How the system knows it has seen a key:**

There is an `IdempotencyRecord` table with a `unique_together` constraint on `(merchant, idempotency_key)`. The view does:

```python
# Fast path — before acquiring any lock
try:
    existing = IdempotencyRecord.objects.get(
        merchant=merchant,
        idempotency_key=idempotency_key
    )
    return Response(existing.response_body, status=existing.response_status)
except IdempotencyRecord.DoesNotExist:
    pass  # First time — proceed
```

The record is created inside the same `transaction.atomic()` block as the payout:

```python
IdempotencyRecord.objects.get_or_create(
    merchant=merchant,
    idempotency_key=idempotency_key,
    defaults={
        'response_body':   response_body,
        'response_status': response_status,
    }
)
```

**What if the first request is still in flight when the second arrives?**

The second request passes the fast-path check (no record exists yet), enters the `transaction.atomic()` block, and tries to `SELECT FOR UPDATE` the same ledger rows. PostgreSQL blocks it until the first transaction commits. When it unblocks, one of two things happens:
- First request succeeded: the `IdempotencyRecord` now exists. `get_or_create` returns the existing record. The second request writes nothing new.
- First request failed and rolled back: neither the payout nor the idempotency record was written. The second request proceeds as if it were the first.

The `unique_together` constraint is the final safety net: even if two requests somehow race past all checks, the DB will reject the second `INSERT` with an IntegrityError.

---

## 4. The State Machine

**Where failed → completed (and all illegal transitions) are blocked:**

In `payouts/models.py`:

```python
LEGAL_TRANSITIONS = {
    PENDING:    [PROCESSING],
    PROCESSING: [COMPLETED, FAILED],
    COMPLETED:  [],   # terminal — no exits
    FAILED:     [],   # terminal — no exits
}

def can_transition_to(self, new_status: str) -> bool:
    return new_status in self.LEGAL_TRANSITIONS.get(self.status, [])

def transition_to(self, new_status: str):
    if not self.can_transition_to(new_status):
        raise ValueError(
            f"Illegal state transition: {self.status} → {new_status}"
        )
    self.status = new_status
    self.save(update_fields=['status', 'updated_at'])
```

`COMPLETED` and `FAILED` both map to empty lists. `can_transition_to` returns `False` for any target state. `transition_to` raises a `ValueError` before touching the database.

In `tasks.py`, before every status change:
```python
if not payout.can_transition_to(Payout.COMPLETED):
    raise ValueError(f"Illegal transition: {payout.status} → completed")
```

This check runs inside a `SELECT FOR UPDATE` transaction, so no concurrent worker can sneak in a conflicting update.

---

## 5. The AI Audit

**What AI gave me (wrong):**

```python
# AI-generated version — WRONG
with transaction.atomic():
    payout = Payout.objects.select_for_update().get(id=merchant.id)
    balance = merchant.ledger_entries.aggregate(
        total=Sum('amount_paise')
    )['total'] or 0
    
    if balance >= amount_paise:
        payout = Payout.objects.create(...)
```

**What's wrong with it:**

Two bugs:
1. It locked the `Payout` table but not `LedgerEntry`. The balance read (`ledger_entries.aggregate(...)`) is an unlocked read — another concurrent transaction can still insert a debit ledger entry between the read and the create. The lock on `Payout` rows does nothing to protect the balance check.
2. The aggregate doesn't separate credits from debits. A single `SUM` of all `amount_paise` values is meaningless because both credits and debits are stored as positive integers. You'd need `SUM(credits) - SUM(debits)`, not `SUM(all entries)`.

**What I replaced it with:**

```python
with transaction.atomic():
    # Lock LEDGER ENTRY rows — this is what the balance is derived from
    credits_debits = (
        LedgerEntry.objects
        .select_for_update()        # Lock what actually holds the balance
        .filter(merchant=merchant)
        .aggregate(
            total_credits=Sum('amount_paise', filter=Q(entry_type='credit')),
            total_debits=Sum('amount_paise',  filter=Q(entry_type='debit'))
        )
    )
    available = (credits_debits['total_credits'] or 0) - (credits_debits['total_debits'] or 0)
    
    # Also lock and sum in-flight payouts
    held = (
        Payout.objects
        .select_for_update()
        .filter(merchant=merchant, status__in=['pending', 'processing'])
        .aggregate(total=Sum('amount_paise'))['total'] or 0
    )
    
    if available - held >= amount_paise:
        payout = Payout.objects.create(...)
        LedgerEntry.objects.create(entry_type='debit', ...)
```

The key insight: **lock the table that defines the invariant**. The balance lives in `LedgerEntry`, so that's what needs the `SELECT FOR UPDATE`. Locking `Payout` rows alone is security theater.
