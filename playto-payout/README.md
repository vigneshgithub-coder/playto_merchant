# Playto Payout Engine

> Cross-border payout infrastructure — merchants accumulate USD balance, withdraw to Indian bank accounts in INR.

## Tech Stack

- **Backend**: Django 4.2 + Django REST Framework
- **Frontend**: React 18 + Tailwind CSS
- **Database**: PostgreSQL 15
- **Queue**: Celery + Redis
- **Jobs**: Celery Beat (retry stuck payouts every 60s)

---

## Prerequisites

Make sure these are installed on your machine:

| Tool | Version | Install |
|------|---------|---------|
| Python | 3.11+ | [python.org](https://python.org) |
| Node.js | 18+ | [nodejs.org](https://nodejs.org) |
| PostgreSQL | 15+ | [postgresql.org](https://postgresql.org) |
| Redis | 7+ | `brew install redis` / `apt install redis` |

---

## Option A — Manual Setup (Recommended for local dev)

### 1. Clone and enter the project

```bash
git clone <your-repo-url>
cd playto-payout
```

### 2. Create PostgreSQL database

```bash
psql -U postgres
CREATE DATABASE playto_payout;
\q
```

### 3. Backend setup

```bash
cd backend

# Create virtual environment
python -m venv venv

# Activate it
source venv/bin/activate          # Mac/Linux
# OR
venv\Scripts\activate             # Windows

# Install dependencies
pip install -r requirements.txt

# Create .env from example
cp .env.example .env
# Edit .env if your DB password is different

# Run migrations
python manage.py makemigrations merchants payouts
python manage.py migrate

# Seed with test data (3 merchants, ~₹1 lakh balance each)
python seed.py

# Create admin user (optional)
python manage.py createsuperuser
```

### 4. Start Redis (in a separate terminal)

```bash
# Mac
brew services start redis

# Linux
sudo service redis-server start

# Or run directly
redis-server
```

### 5. Start Django (Terminal 1)

```bash
cd backend
source venv/bin/activate
python manage.py runserver
# → http://localhost:8000
```

### 6. Start Celery Worker (Terminal 2)

```bash
cd backend
source venv/bin/activate
celery -A config worker --loglevel=info
```

### 7. Start Celery Beat — retry stuck payouts (Terminal 3)

```bash
cd backend
source venv/bin/activate
celery -A config beat --loglevel=info
```

### 8. Frontend setup (Terminal 4)

```bash
cd frontend
npm install
npm start
# → http://localhost:3000
```

---

## Option B — Docker Compose (One command)

```bash
# From the project root
docker-compose up --build

# Access:
# Frontend  → http://localhost:3000
# Backend   → http://localhost:8000
# API Docs  → http://localhost:8000/api/docs/
# Admin     → http://localhost:8000/admin/
```

---

## API Reference

### POST `/api/v1/payouts/`

Create a payout request.

**Headers:**
```
Content-Type: application/json
Idempotency-Key: <uuid>          ← Required
```

**Body:**
```json
{
  "merchant_id": 1,
  "amount_paise": 50000,
  "bank_account_id": 1
}
```

**Responses:**
- `201` — Payout created
- `402` — Insufficient balance
- `400` — Validation error / missing idempotency key
- `404` — Merchant or bank account not found

---

### GET `/api/v1/payouts/list/?merchant_id=1`

List all payouts for a merchant.

---

### GET `/api/v1/merchants/`

List all merchants with balance and ledger entries.

---

### GET `/api/v1/merchants/<id>/`

Single merchant dashboard data.

---

## Running Tests

```bash
cd backend
source venv/bin/activate
python manage.py test payouts
```

Tests cover:
1. **Concurrency** — Two simultaneous ₹60 requests against ₹100 balance → exactly 1 succeeds
2. **Idempotency** — Same key twice → same response, 1 payout in DB
3. **State machine** — Illegal transitions raise ValueError

---

## Payout Lifecycle

```
pending → processing → completed
                    ↘ failed (funds returned to ledger atomically)
```

- **70%** succeed → `completed`
- **20%** fail → `failed`, debit ledger entry reversed with a credit
- **10%** hang → detected by `retry_stuck_payouts` beat task after 30s → retry (max 3×) → `failed`

---

## Key Design Decisions

### Money as integers (paise)
All amounts are `BigIntegerField` in paise. `₹100.50 = 10050`. Zero floats anywhere in the codebase.

### Ledger model (append-only)
Every credit and debit is an immutable `LedgerEntry` row. Balance is always derived via `SUM(credits) - SUM(debits)` at query time. Nothing is ever updated or deleted.

### Concurrency via `SELECT FOR UPDATE`
Balance check + payout creation happen inside a single `transaction.atomic()` with `LedgerEntry.objects.select_for_update()`. PostgreSQL row-level locks prevent two concurrent transactions from both seeing the same balance.

### Idempotency via DB constraint
`IdempotencyRecord` has a `unique_together` on `(merchant, idempotency_key)`. The response is cached inside the same transaction as the payout. Second call returns the cached response without touching the payout logic.
