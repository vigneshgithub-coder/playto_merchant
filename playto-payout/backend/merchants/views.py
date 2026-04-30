from rest_framework import generics
from .models import Merchant
from .serializers import MerchantDashboardSerializer


class MerchantListView(generics.ListAPIView):
    queryset = Merchant.objects.prefetch_related('bank_accounts', 'ledger_entries', 'payouts')
    serializer_class = MerchantDashboardSerializer


class MerchantDetailView(generics.RetrieveAPIView):
    queryset = Merchant.objects.prefetch_related('bank_accounts', 'ledger_entries', 'payouts')
    serializer_class = MerchantDashboardSerializer
    lookup_field = 'id'
