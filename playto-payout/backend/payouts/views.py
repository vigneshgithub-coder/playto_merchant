import logging
from django.db import transaction
from django.db.models import Sum, Q
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.generics import ListAPIView

from merchants.models import Merchant, BankAccount, LedgerEntry
from .models import Payout, IdempotencyRecord
from .serializers import PayoutCreateSerializer, PayoutSerializer
from .tasks import process_payout

logger = logging.getLogger(__name__)

class PayoutCreateView(APIView):
    def post(self, request):
        # 1. Idempotency Check (Fast Path - Header Check)
        idempotency_key = request.headers.get('Idempotency-Key')
        if not idempotency_key:
            return Response({'error': 'Idempotency-Key header is required'}, status=400)

        # 2. Input Validation
        serializer = PayoutCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        merchant_id = serializer.validated_data['merchant_id']
        amount_paise = serializer.validated_data['amount_paise']
        bank_account_id = serializer.validated_data['bank_account_id']

        try:
            # Check Merchant Existence first
            merchant = Merchant.objects.get(id=merchant_id)
            
            # ── EDGE CASE FIX ──
            # We must validate the Bank Account BEFORE the balance check logic.
            # This ensures an invalid bank ID returns 404 instead of 402/500.
            try:
                bank_account = BankAccount.objects.get(
                    id=bank_account_id, 
                    merchant=merchant, 
                    is_active=True
                )
            except BankAccount.DoesNotExist:
                return Response({'error': 'Bank account not found or inactive'}, status=404)

            # ── ATOMIC CRITICAL SECTION ──
            with transaction.atomic():
                # 3. THE "MASTER LOCK": Lock the Merchant row itself.
                merchant = Merchant.objects.select_for_update().get(id=merchant_id)

                # 4. Idempotency Check (Inside Transaction & Locked)
                idempotency, created = IdempotencyRecord.objects.select_for_update().get_or_create(
                    merchant=merchant,
                    idempotency_key=idempotency_key,
                    defaults={'response_body': {}, 'response_status': 0}
                )

                if not created and idempotency.response_status != 0:
                    return Response(idempotency.response_body, status=idempotency.response_status)

                # 5. Calculate Balance
                stats = LedgerEntry.objects.filter(merchant=merchant).aggregate(
                    total_credits=Sum('amount_paise', filter=Q(entry_type='credit')),
                    total_debits=Sum('amount_paise', filter=Q(entry_type='debit'))
                )
                
                net_balance = (stats['total_credits'] or 0) - (stats['total_debits'] or 0)

                # Count held funds (Pending/Processing payouts)
                held = Payout.objects.filter(
                    merchant=merchant, 
                    status__in=[Payout.PENDING, Payout.PROCESSING]
                ).aggregate(total=Sum('amount_paise'))['total'] or 0

                available = net_balance - held

                if available < amount_paise:
                    response_body = {
                        'error': 'Insufficient balance',
                        'available_paise': available,
                        'requested_paise': amount_paise,
                    }
                    response_status = 402
                else:
                    # 6. Finalize Payout & Debit
                    payout = Payout.objects.create(
                        merchant=merchant,
                        bank_account=bank_account,
                        amount_paise=amount_paise,
                        status=Payout.PENDING,
                        idempotency_key=idempotency_key,
                    )
                    
                    LedgerEntry.objects.create(
                        merchant=merchant,
                        entry_type=LedgerEntry.DEBIT,
                        amount_paise=amount_paise,
                        description=f'Payout request #{payout.id}',
                        reference_id=str(payout.id),
                    )
                    
                    response_body = PayoutSerializer(payout).data
                    response_status = 201

                # 7. Update Idempotency Record
                idempotency.response_body = response_body
                idempotency.response_status = response_status
                idempotency.save()

                # 8. Trigger Celery (Only after DB commit)
                if response_status == 201:
                    transaction.on_commit(lambda: process_payout.delay(payout.id))

                return Response(response_body, status=response_status)

        except Merchant.DoesNotExist:
            return Response({'error': 'Merchant not found'}, status=404)
        except Exception as e:
            logger.exception(f"Payout creation failed: {str(e)}")
            return Response({'error': 'Internal Server Error'}, status=500)

class PayoutListView(ListAPIView):
    serializer_class = PayoutSerializer

    def get_queryset(self):
        merchant_id = self.request.query_params.get('merchant_id', 1)
        return Payout.objects.filter(merchant_id=merchant_id).order_by('-created_at')