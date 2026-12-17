from django.urls import path

from .views import (
    KnowledgeDocumentListView,
    KnowledgeDocumentUploadView,
    SupportTicketDetailView,
    SupportTicketListCreateView,
    TicketAssignmentView,
    TicketAIAnalysisView,
    TicketResolutionView,
    TicketStatusUpdateView,
)


app_name = 'it_helpdesk'

urlpatterns = [
    path(
        'documents/',
        KnowledgeDocumentListView.as_view(),
        name='knowledge-document-list',
    ),
    path(
        'documents/upload/',
        KnowledgeDocumentUploadView.as_view(),
        name='knowledge-document-upload',
    ),
    path('tickets/', SupportTicketListCreateView.as_view(), name='ticket-list'),
    path(
        'tickets/<int:pk>/',
        SupportTicketDetailView.as_view(),
        name='ticket-detail',
    ),
    path(
        'tickets/<int:pk>/status/',
        TicketStatusUpdateView.as_view(),
        name='ticket-status',
    ),
    path(
        'tickets/<int:pk>/assignment/',
        TicketAssignmentView.as_view(),
        name='ticket-assignment',
    ),
    path(
        'tickets/<int:pk>/resolution/',
        TicketResolutionView.as_view(),
        name='ticket-resolution',
    ),
    path(
        'tickets/<int:pk>/analyze/',
        TicketAIAnalysisView.as_view(),
        name='ticket-analyze',
    ),
]
