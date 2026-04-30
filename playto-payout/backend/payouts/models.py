from django.db import models
from merchants.models import Merchant, BankAccount


class Payout(models.Model):
    # ── State machine states ───────────────────────────────────────
    PENDING    = 'pending'
    PROCESSING = 'processing'
    COMPLETED  = 'completed'
    FAILED     = 'failed'

    STATUS_CHOICES = [
        (PENDING,    'Pending'),
        (PROCESSING, 'Processing'),
        (COMPLETED,  'Completed'),
        (FAILED,     'Failed'),
    ]

    # Only these forward transitions are legal.
    # completed and failed are terminal — empty list means no exit.
    LEGAL_TRANSITIONS = {
        PENDING:    [PROCESSING],
        PROCESSING: [COMPLETED, FAILED],
        COMPLETED:  [],
        FAILED:     [],
    }

    merchant        = models.ForeignKey(Merchant, on_delete=models.CASCADE, related_name='payouts')
    bank_account    = models.ForeignKey(BankAccount, on_delete=models.PROTECT)
    amount_paise    = models.BigIntegerField()  # Always positive, never float
    status          = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING)
    attempt_count   = models.IntegerField(default=0)
    idempotency_key = models.CharField(max_length=255)
    failure_reason  = models.TextField(null=True, blank=True)
    created_at      = models.DateTimeField(auto_now_add=True)
    updated_at      = models.DateTimeField(auto_now=True)
    processing_started_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        # Idempotency key is scoped per merchant, not globally unique
        unique_together = [('merchant', 'idempotency_key')]
        ordering = ['-created_at']

    def can_transition_to(self, new_status: str) -> bool:
        """State machine guard. Returns False for any illegal transition."""
        return new_status in self.LEGAL_TRANSITIONS.get(self.status, [])

    def transition_to(self, new_status: str):
        """
        Enforces state machine. Raises ValueError on illegal transitions.
        This is where failed -> completed is blocked.
        """
        if not self.can_transition_to(new_status):
            raise ValueError(
                f"Illegal state transition: {self.status} → {new_status}"
            )
        self.status = new_status
        self.save(update_fields=['status', 'updated_at'])

    def __str__(self):
        return f"Payout #{self.id} | {self.merchant.name} | {self.amount_paise}p | {self.status}"


class IdempotencyRecord(models.Model):
    """
    Caches the HTTP response for a given (merchant, idempotency_key) pair.
    Second call with same key returns this cached response exactly.
    Keys expire after 24 hours (enforced in view cleanup).
    """
    merchant        = models.ForeignKey(Merchant, on_delete=models.CASCADE)
    idempotency_key = models.CharField(max_length=255)
    response_body   = models.JSONField()
    response_status = models.IntegerField()
    created_at      = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('merchant', 'idempotency_key')]
        indexes = [
            models.Index(fields=['merchant', 'idempotency_key']),
        ]

    def __str__(self):
        return f"IdempotencyRecord | merchant={self.merchant_id} | key={self.idempotency_key}"
