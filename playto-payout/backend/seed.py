"""
Seed script — populates 3 merchants with bank accounts and credit history.

Run with:
    python manage.py shell < seed.py
OR:
    python seed.py  (from the backend/ directory, Django must be configured)
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from merchants.models import Merchant, BankAccount, LedgerEntry
from payouts.models import Payout, IdempotencyRecord

# ── Wipe existing data ─────────────────────────────────────────────
print("Clearing existing data...")
IdempotencyRecord.objects.all().delete()
Payout.objects.all().delete()
LedgerEntry.objects.all().delete()
BankAccount.objects.all().delete()
Merchant.objects.all().delete()

# ── Seed data ──────────────────────────────────────────────────────
merchants_data = [
    {
        'name': 'Acme Design Studio',
        'email': 'acme@example.com',
        'bank': {
            'account_number': '1234567890',
            'ifsc_code': 'HDFC0001234',
            'account_holder_name': 'Acme Design Studio',
        },
        'credits': [
            (50_000_00, 'Client payment - Logo & brand identity project'),
            (30_000_00, 'Client payment - Website redesign (US client)'),
            (12_500_00, 'Client payment - Social media kit'),
        ],
    },
    {
        'name': 'Bravo Freelance Dev',
        'email': 'bravo@example.com',
        'bank': {
            'account_number': '9876543210',
            'ifsc_code': 'ICIC0005678',
            'account_holder_name': 'Ravi Kumar',
        },
        'credits': [
            (15_000_00, 'Client payment - REST API integration'),
            (25_000_00, 'Client payment - React Native mobile app'),
            (8_000_00,  'Client payment - Bug fixes & QA'),
        ],
    },
    {
        'name': 'Charlie Content Co',
        'email': 'charlie@example.com',
        'bank': {
            'account_number': '1122334455',
            'ifsc_code': 'SBIN0009876',
            'account_holder_name': 'Charlie Content Co',
        },
        'credits': [
            (10_000_00, 'Client payment - 20 SEO blog articles'),
            (5_000_00,  'Client payment - Email newsletter (monthly)'),
            (7_500_00,  'Client payment - LinkedIn content strategy'),
        ],
    },
]

print("\nSeeding merchants...\n")
for m_data in merchants_data:
    merchant = Merchant.objects.create(
        name=m_data['name'],
        email=m_data['email'],
    )
    BankAccount.objects.create(merchant=merchant, **m_data['bank'])

    total = 0
    for amount_paise, desc in m_data['credits']:
        LedgerEntry.objects.create(
            merchant=merchant,
            entry_type='credit',
            amount_paise=amount_paise,
            description=desc,
        )
        total += amount_paise

    print(f"  ✓ {merchant.name}")
    print(f"    Email   : {merchant.email}")
    print(f"    Bank    : {m_data['bank']['account_number']} ({m_data['bank']['ifsc_code']})")
    print(f"    Balance : ₹{total/100:,.2f}")
    print()

print("Seed complete! 3 merchants ready.")
print("\nAdmin login: python manage.py createsuperuser")
