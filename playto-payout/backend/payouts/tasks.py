import random
import logging
from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from merchants.models import LedgerEntry
from .models import Payout

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
PROCESSING_TIMEOUT_SECONDS = 30


@shared_task(bind=True, max_retries=3)
def process_payout(self, payout_id: int):
    """
    Simulates bank settlement:
      70% → success (completed)
      20% → failure (failed, funds returned)
      10% → hang (timeout task detects and retries)
    """
    try:
        with transaction.atomic():
            try:
                payout = Payout.objects.select_for_update().get(id=payout_id)
            except Payout.DoesNotExist:
                logger.error(f"Payout {payout_id} not found")
                return

            if payout.status != Payout.PENDING:
                logger.info(f"Payout {payout_id} already {payout.status} — skipping")
                return

            if not payout.can_transition_to(Payout.PROCESSING):
                logger.error(f"Cannot transition payout {payout_id} to processing")
                return

            payout.status = Payout.PROCESSING
            payout.attempt_count += 1
            payout.processing_started_at = timezone.now()
            payout.save(update_fields=['status', 'attempt_count', 'processing_started_at', 'updated_at'])
            logger.info(f"Payout {payout_id} → processing (attempt {payout.attempt_count})")

    except Exception as exc:
        logger.exception(f"Error transitioning payout {payout_id} to processing")
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)

    # Simulate bank response outside the lock
    outcome = random.choices(
        ['success', 'failure', 'hang'],
        weights=[70, 20, 10],
        k=1
    )[0]

    logger.info(f"Payout {payout_id} bank outcome: {outcome}")

    if outcome == 'hang':
        # Leave in processing — retry_stuck_payouts task will handle it
        logger.info(f"Payout {payout_id} is hanging — timeout watcher will retry")
        return

    _finalize_payout(payout_id, success=(outcome == 'success'))


def _finalize_payout(payout_id: int, success: bool):
    """
    Atomically transitions payout to completed or failed.
    On failure, returns funds to merchant's ledger in the SAME transaction.
    """
    with transaction.atomic():
        try:
            payout = Payout.objects.select_for_update().get(id=payout_id)
        except Payout.DoesNotExist:
            logger.error(f"Payout {payout_id} not found during finalize")
            return

        if payout.status != Payout.PROCESSING:
            logger.warning(f"Payout {payout_id} is {payout.status}, not processing — skipping finalize")
            return

        if success:
            # State machine guard: processing → completed
            if not payout.can_transition_to(Payout.COMPLETED):
                raise ValueError(f"Illegal transition: {payout.status} → completed")
            payout.status = Payout.COMPLETED
            payout.save(update_fields=['status', 'updated_at'])
            logger.info(f"Payout {payout_id} → completed ✓")
        else:
            # State machine guard: processing → failed
            if not payout.can_transition_to(Payout.FAILED):
                raise ValueError(f"Illegal transition: {payout.status} → failed")
            payout.status = Payout.FAILED
            payout.failure_reason = 'Bank settlement failed'
            payout.save(update_fields=['status', 'failure_reason', 'updated_at'])

            # Return funds atomically — this credit happens in the SAME
            # transaction as the status change. Either both happen or neither.
            LedgerEntry.objects.create(
                merchant=payout.merchant,
                entry_type=LedgerEntry.CREDIT,
                amount_paise=payout.amount_paise,
                description=f'Refund for failed payout #{payout.id}',
                reference_id=str(payout.id),
            )
            logger.info(f"Payout {payout_id} → failed, ₹{payout.amount_paise/100:.2f} returned ✗")


@shared_task
def retry_stuck_payouts():
    """
    Runs every 60 seconds via Celery Beat.
    Finds payouts stuck in 'processing' for > 30 seconds.
    Retries with exponential backoff, max 3 attempts, then marks failed.
    """
    timeout_threshold = timezone.now() - timedelta(seconds=PROCESSING_TIMEOUT_SECONDS)

    stuck_payouts = Payout.objects.filter(
        status=Payout.PROCESSING,
        processing_started_at__lt=timeout_threshold
    )

    for payout in stuck_payouts:
        logger.warning(f"Stuck payout detected: #{payout.id}, attempts={payout.attempt_count}")

        if payout.attempt_count >= MAX_ATTEMPTS:
            logger.error(f"Payout #{payout.id} exceeded max retries — marking failed")
            _finalize_payout(payout.id, success=False)
        else:
            # Reset to pending so process_payout can pick it up again
            with transaction.atomic():
                p = Payout.objects.select_for_update().get(id=payout.id)
                if p.status == Payout.PROCESSING:
                    p.status = Payout.PENDING
                    p.save(update_fields=['status', 'updated_at'])

            # Exponential backoff: 2^attempt seconds (2s, 4s, 8s)
            backoff = 2 ** payout.attempt_count
            logger.info(f"Retrying payout #{payout.id} in {backoff}s")
            process_payout.apply_async(args=[payout.id], countdown=backoff)
