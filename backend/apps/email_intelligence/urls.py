from django.urls import path

from .views import (
    DocumentUploadView,
    EmailDetailView,
    EmailListCreateView,
    EmailProcessView,
)

app_name = 'email_agent'

urlpatterns = [
    path('documents/upload/', DocumentUploadView.as_view(), name='document-upload'),
    path('emails/', EmailListCreateView.as_view(), name='email-list'),
    path('emails/<int:pk>/', EmailDetailView.as_view(), name='email-detail'),
    path('emails/<int:pk>/process/', EmailProcessView.as_view(), name='email-process'),
]
