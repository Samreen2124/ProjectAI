from django.urls import path

from .views import (
    InvoiceDetailView,
    InvoiceExtractionView,
    InvoiceListView,
    InvoiceReviewView,
    InvoiceUploadView,
)


app_name = 'finance'

urlpatterns = [
    path('invoices/upload/', InvoiceUploadView.as_view(), name='invoice-upload'),
    path('invoices/', InvoiceListView.as_view(), name='invoice-list'),
    path(
        'invoices/<int:pk>/extract/',
        InvoiceExtractionView.as_view(),
        name='invoice-extract',
    ),
    path(
        'invoices/<int:pk>/review/',
        InvoiceReviewView.as_view(),
        name='invoice-review',
    ),
    path('invoices/<int:pk>/', InvoiceDetailView.as_view(), name='invoice-detail'),
]
