from django.urls import path
from .views import MerchantListView, MerchantDetailView

urlpatterns = [
    path('merchants/', MerchantListView.as_view(), name='merchant-list'),
    path('merchants/<int:id>/', MerchantDetailView.as_view(), name='merchant-detail'),
]
