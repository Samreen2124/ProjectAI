from django.db import transaction

from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .models import User
from .permissions import IsAdminRole
from .serializers import (
    AdminUserCreateSerializer,
    AdminUserSerializer,
    EmailTokenObtainPairSerializer,
    LogoutSerializer,
    ProfileSerializer,
    RegistrationSerializer,
)


class RegisterView(generics.CreateAPIView):
    permission_classes = (AllowAny,)
    serializer_class = RegistrationSerializer


class LoginView(TokenObtainPairView):
    permission_classes = (AllowAny,)
    serializer_class = EmailTokenObtainPairSerializer


class RefreshView(TokenRefreshView):
    permission_classes = (AllowAny,)


class LogoutView(generics.GenericAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = LogoutSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            serializer.validated_data['refresh'].blacklist()
        except TokenError as exc:
            raise ValidationError(
                {'refresh': 'Refresh token is invalid, expired, or already revoked.'}
            ) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileView(generics.RetrieveUpdateAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = ProfileSerializer

    def get_object(self):
        return self.request.user


class AdminUserListCreateView(generics.ListCreateAPIView):
    permission_classes = (IsAdminRole,)
    serializer_class = AdminUserSerializer
    queryset = User.objects.order_by('email')

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return AdminUserCreateSerializer
        return AdminUserSerializer


class AdminUserDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = (IsAdminRole,)
    serializer_class = AdminUserSerializer
    queryset = User.objects.all()

    def perform_update(self, serializer):
        with transaction.atomic():
            active_admin_ids = list(
                User.objects.select_for_update()
                .filter(role=User.Role.ADMIN, is_active=True)
                .values_list('pk', flat=True)
            )
            user = User.objects.select_for_update().get(
                pk=serializer.instance.pk
            )
            will_be_admin = (
                serializer.validated_data.get('role', user.role)
                == User.Role.ADMIN
                and serializer.validated_data.get('is_active', user.is_active)
            )
            is_active_admin = (
                user.role == User.Role.ADMIN and user.is_active
            )
            if is_active_admin and not will_be_admin and len(active_admin_ids) <= 1:
                raise ValidationError(
                    {'detail': 'At least one active ADMIN account must remain.'}
                )

            serializer.instance = user
            serializer.save()
