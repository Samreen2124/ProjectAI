from django.urls import path

from .views import (
    CandidateAnalysisView,
    CandidateDetailView,
    CandidateListView,
    CandidateReviewView,
    JobDescriptionDetailView,
    JobDescriptionListCreateView,
    ResumeUploadView,
)

app_name = 'hr_screening'

urlpatterns = [
    path('jobs/', JobDescriptionListCreateView.as_view(), name='job-list'),
    path('jobs/<int:pk>/', JobDescriptionDetailView.as_view(), name='job-detail'),
    path(
        'jobs/<int:job_pk>/candidates/',
        CandidateListView.as_view(),
        name='candidate-list',
    ),
    path(
        'jobs/<int:job_pk>/candidates/upload/',
        ResumeUploadView.as_view(),
        name='candidate-upload',
    ),
    path(
        'candidates/<int:pk>/analyze/',
        CandidateAnalysisView.as_view(),
        name='candidate-analyze',
    ),
    path(
        'candidates/<int:pk>/review/',
        CandidateReviewView.as_view(),
        name='candidate-review',
    ),
    path('candidates/<int:pk>/', CandidateDetailView.as_view(), name='candidate-detail'),
]
