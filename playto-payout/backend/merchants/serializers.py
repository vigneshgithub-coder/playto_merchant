from rest_framework import serializers
from django.db.models import Sum, Q
from .models import Merchant, BankAccount, LedgerEntry


class BankAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = BankAccount
        fields = ['id', 'account_number', 'ifsc_code', 'account_holder_name', 'is_active']


class LedgerEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = LedgerEntry
        fields = ['id', 'entry_type', 'amount_paise', 'description', 'reference_id', 'created_at']


class MerchantDashboardSerializer(serializers.ModelSerializer):
    available_balance_paise = serializers.SerializerMethodField()
    held_balance_paise = serializers.SerializerMethodField()
    recent_entries = serializers.SerializerMethodField()
    bank_accounts = BankAccountSerializer(many=True)

    class Meta:
        model = Merchant
        fields = [
            'id', 'name', 'email',
            'available_balance_paise', 'held_balance_paise',
            'recent_entries', 'bank_accounts'
        ]

    def get_available_balance_paise(self, obj):
        """
        Balance computed 100% at DB level via SUM aggregation.
        No Python arithmetic on fetched rows.
        credits - debits = available balance
        """
        result = obj.ledger_entries.aggregate(
            total_credits=Sum('amount_paise', filter=Q(entry_type='credit')),
            total_debits=Sum('amount_paise', filter=Q(entry_type='debit'))
        )
        credits = result['total_credits'] or 0
        debits = result['total_debits'] or 0
        return credits - debits

    def get_held_balance_paise(self, obj):
        """Funds locked in pending/processing payouts."""
        from django.db.models import Sum
        result = obj.payouts.filter(
            status__in=['pending', 'processing']
        ).aggregate(total=Sum('amount_paise'))
        return result['total'] or 0

    def get_recent_entries(self, obj):
        entries = obj.ledger_entries.all()[:20]
        return LedgerEntrySerializer(entries, many=True).data
