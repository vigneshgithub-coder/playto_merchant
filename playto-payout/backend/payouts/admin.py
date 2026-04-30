from django.contrib import admin
from .models import Payout, IdempotencyRecord

@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = ['id', 'merchant', 'amount_paise', 'status', 'attempt_count', 'created_at', 'updated_at']
    list_filter  = ['status', 'merchant']
    readonly_fields = ['idempotency_key', 'created_at', 'updated_at']

@admin.register(IdempotencyRecord)
class IdempotencyRecordAdmin(admin.ModelAdmin):
    list_display = ['id', 'merchant', 'idempotency_key', 'response_status', 'created_at']
