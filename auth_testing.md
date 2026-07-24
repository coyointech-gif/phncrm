# Auth Testing Checklist (Bug Verification Iteration 64)

Focused checklist used for the staff/role-permission bug verification:

1. Confirm `/api/auth/login` + OTP verification can produce an access token for existing superadmin/manager fixtures.
2. Confirm `GET /api/auth/me` accepts `Authorization: Bearer <token>` and returns the authenticated user with a `permissions` array.
3. Confirm edited built-in role permissions are reflected by:
   - `GET /api/roles/matrix`
   - a fresh manager `GET /api/auth/me`
   - frontend sidebar visibility and direct-route guard behavior.
4. Confirm reset of `/api/roles/matrix/manager` restores default manager permissions.

No external auth provider was involved in this app-specific JWT flow.