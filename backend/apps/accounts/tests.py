from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APITestCase
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_201_CREATED,
    HTTP_204_NO_CONTENT,
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_403_FORBIDDEN,
)

from .permissions import (
    IsAdminOrHRRole,
    IsAdminRole,
    IsEmployeeRole,
    IsFinanceRole,
    IsHRRole,
    IsITRole,
)

User = get_user_model()


class RegistrationTests(APITestCase):
    def setUp(self):
        self.url = reverse('accounts:register')

    def registration_data(self, **overrides):
        data = {
            'full_name': 'Taylor Example',
            'email': 'taylor@example.com',
            'password': 'S3cure-lantern!47-shade',
            'password_confirm': 'S3cure-lantern!47-shade',
        }
        data.update(overrides)
        return data

    def test_registration_hashes_password_and_assigns_employee_role(self):
        response = self.client.post(
            self.url,
            self.registration_data(role=User.Role.ADMIN),
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_201_CREATED)
        user = User.objects.get(email='taylor@example.com')
        self.assertTrue(user.check_password('S3cure-lantern!47-shade'))
        self.assertNotEqual(user.password, 'S3cure-lantern!47-shade')
        self.assertEqual(user.role, User.Role.EMPLOYEE)
        self.assertNotIn('password', response.data)

    def test_registration_rejects_password_mismatch(self):
        response = self.client.post(
            self.url,
            self.registration_data(password_confirm='different-password'),
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('password_confirm', response.data)

    def test_registration_rejects_weak_password(self):
        response = self.client.post(
            self.url,
            self.registration_data(password='password', password_confirm='password'),
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('password', response.data)

    def test_registration_rejects_duplicate_email_case_insensitively(self):
        User.objects.create_user(
            email='taylor@example.com',
            full_name='Taylor Example',
            password='S3cure-lantern!47-shade',
        )

        response = self.client.post(
            self.url,
            self.registration_data(email='TAYLOR@example.com'),
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)


class AuthenticationTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='taylor@example.com',
            full_name='Taylor Example',
            password='S3cure-lantern!47-shade',
        )

    def login(self, email=None):
        return self.client.post(
            reverse('accounts:login'),
            {
                'email': email or self.user.email,
                'password': 'S3cure-lantern!47-shade',
            },
            format='json',
        )

    def test_login_returns_access_and_refresh_tokens_for_email(self):
        response = self.login(email='TAYLOR@example.com')

        self.assertEqual(response.status_code, HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

    def test_login_rejects_invalid_password(self):
        response = self.client.post(
            reverse('accounts:login'),
            {'email': self.user.email, 'password': 'wrong-password'},
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_401_UNAUTHORIZED)

    def test_profile_requires_authentication_and_cannot_change_role(self):
        profile_url = reverse('accounts:profile')
        self.assertEqual(
            self.client.get(profile_url).status_code,
            HTTP_401_UNAUTHORIZED,
        )

        tokens = self.login().data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        response = self.client.patch(
            profile_url,
            {'full_name': 'Taylor Updated', 'role': User.Role.ADMIN},
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.full_name, 'Taylor Updated')
        self.assertEqual(self.user.role, User.Role.EMPLOYEE)

    def test_refresh_rotates_token_and_blacklists_old_refresh(self):
        refresh = self.login().data['refresh']
        refresh_url = reverse('accounts:token_refresh')

        response = self.client.post(refresh_url, {'refresh': refresh}, format='json')
        self.assertEqual(response.status_code, HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

        reused_response = self.client.post(
            refresh_url,
            {'refresh': refresh},
            format='json',
        )
        self.assertEqual(reused_response.status_code, HTTP_401_UNAUTHORIZED)

    def test_logout_blacklists_only_authenticated_users_refresh_token(self):
        other_user = User.objects.create_user(
            email='other@example.com',
            full_name='Other Example',
            password='A-different!7-long-password',
        )
        own_tokens = self.login().data
        other_response = self.client.post(
            reverse('accounts:login'),
            {
                'email': other_user.email,
                'password': 'A-different!7-long-password',
            },
            format='json',
        )
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {own_tokens['access']}"
        )
        logout_url = reverse('accounts:logout')

        wrong_owner_response = self.client.post(
            logout_url,
            {'refresh': other_response.data['refresh']},
            format='json',
        )
        self.assertEqual(wrong_owner_response.status_code, HTTP_400_BAD_REQUEST)

        logout_response = self.client.post(
            logout_url,
            {'refresh': own_tokens['refresh']},
            format='json',
        )
        self.assertEqual(logout_response.status_code, HTTP_204_NO_CONTENT)

        refresh_response = self.client.post(
            reverse('accounts:token_refresh'),
            {'refresh': own_tokens['refresh']},
            format='json',
        )
        self.assertEqual(refresh_response.status_code, HTTP_401_UNAUTHORIZED)


class AdminUserManagementTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email='admin@example.com',
            full_name='Alex Admin',
            password='S3cure-lantern!47-shade',
            role=User.Role.ADMIN,
        )
        self.employee = User.objects.create_user(
            email='employee@example.com',
            full_name='Taylor Example',
            password='S3cure-lantern!47-shade',
        )
        self.list_url = reverse('accounts:user-list')
        self.detail_url = reverse('accounts:user-detail', args=(self.employee.pk,))

    def create_data(self, **overrides):
        data = {
            'full_name': 'Jordan Example',
            'email': 'jordan@example.com',
            'password': 'V3ry-strong-Admin!Password-29',
            'role': User.Role.HR,
        }
        data.update(overrides)
        return data

    def test_user_management_requires_admin_role(self):
        self.assertEqual(
            self.client.get(self.list_url).status_code,
            HTTP_401_UNAUTHORIZED,
        )

        self.client.force_authenticate(user=self.employee)
        self.assertEqual(
            self.client.get(self.list_url).status_code,
            HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(self.list_url, self.create_data(), format='json').status_code,
            HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(
                self.detail_url,
                {'is_active': False},
                format='json',
            ).status_code,
            HTTP_403_FORBIDDEN,
        )
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.is_active)

    def test_admin_can_create_user_with_selected_role_and_hashed_password(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            self.list_url,
            self.create_data(role=User.Role.FINANCE),
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_201_CREATED)
        created = User.objects.get(email='jordan@example.com')
        self.assertEqual(created.role, User.Role.FINANCE)
        self.assertTrue(created.check_password('V3ry-strong-Admin!Password-29'))
        self.assertNotEqual(created.password, 'V3ry-strong-Admin!Password-29')
        self.assertNotIn('password', response.data)

    def test_admin_can_list_users_and_update_role_and_active_status(self):
        self.client.force_authenticate(user=self.admin)

        list_response = self.client.get(self.list_url)
        update_response = self.client.patch(
            self.detail_url,
            {'role': User.Role.IT, 'is_active': False},
            format='json',
        )

        self.assertEqual(list_response.status_code, HTTP_200_OK)
        self.assertEqual(len(list_response.data), 2)
        self.assertEqual(update_response.status_code, HTTP_200_OK)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.role, User.Role.IT)
        self.assertFalse(self.employee.is_active)

    def test_admin_cannot_remove_their_last_active_admin_access(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.patch(
            reverse('accounts:user-detail', args=(self.admin.pk,)),
            {'role': User.Role.EMPLOYEE},
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('At least one active ADMIN', response.data['detail'])
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, User.Role.ADMIN)
        self.assertTrue(self.admin.is_active)


class RolePermissionTests(SimpleTestCase):
    def test_role_permissions_only_allow_their_configured_roles(self):
        permissions = (
            (IsAdminRole, {User.Role.ADMIN}),
            (IsHRRole, {User.Role.HR}),
            (IsFinanceRole, {User.Role.FINANCE}),
            (IsITRole, {User.Role.IT}),
            (IsEmployeeRole, {User.Role.EMPLOYEE}),
            (IsAdminOrHRRole, {User.Role.ADMIN, User.Role.HR}),
        )

        for permission_class, allowed_roles in permissions:
            permission = permission_class()
            for role in User.Role.values:
                request = SimpleNamespace(
                    user=SimpleNamespace(
                        is_authenticated=True,
                        is_active=True,
                        role=role,
                    )
                )
                with self.subTest(permission=permission_class.__name__, role=role):
                    self.assertEqual(
                        permission.has_permission(request, None),
                        role in allowed_roles,
                    )
