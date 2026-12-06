# Staging environment

Staging is a full copy of Lawmate that runs on its own database and on
Paystack **test** keys, so anyone (including Claude) can sign up test accounts
and run test payments without touching production data or money.

## How it is laid out

| Piece     | Production                         | Staging                                      |
|-----------|------------------------------------|----------------------------------------------|
| Branch    | `main`                             | `staging`                                    |
| Backend   | Render `lexopsBE` (lexopsbe.onrender.com) | Render `lawmate-staging-api` (free plan) |
| Frontend  | Vercel, lawmate.com.ng             | Render `lawmate-staging-web` (free plan), staging.lawmate.com.ng |
| Database  | Supabase project (production)      | A **separate** Supabase project              |
| Paystack  | live keys                          | test keys (`sk_test_...` / `pk_test_...`)    |
| `APP_ENV` | `production`                       | `staging`                                    |

Safety rails in code:

- With `APP_ENV=staging` the backend refuses to start unless
  `PAYSTACK_SECRET_KEY` starts with `sk_test_`, so staging can never take real money.
- With `NEXT_PUBLIC_APP_ENV=staging` the frontend shows an amber
  **TEST MODE** strip on every page and tells search engines not to index it.
- Python is pinned to 3.11 via `.python-version` (Render otherwise defaults to 3.14).

## Release flow

1. Merge feature PRs into `staging`. Render deploys staging automatically
   (the backend runs `alembic upgrade head` first, so migrations are tested here first).
2. Check the change on staging (sign up a test firm, run a test payment with a
   Paystack test card such as `4084 0840 8408 4081`, CVV `408`, any future date, PIN `0000`, OTP `123456`).
3. Promote by opening a PR from `staging` into `main` and merging it. Production
   (Render `lexopsBE` + Vercel) deploys from `main`.

## Staging environment variables

Backend (`lawmate-staging-api`):

- `APP_ENV=staging`
- `DATABASE_URL`, `DATABASE_URL_SYNC`: the staging Supabase project's pooler URLs
- `JWT_SECRET`, `ENCRYPTION_KEY`: generated for staging only (never reuse production's)
- `PAYSTACK_SECRET_KEY`, `PAYSTACK_PUBLIC_KEY`: Paystack test keys
- `PAYSTACK_{SOLO,PRO,FIRM,AGENCY}_PLAN_CODE` and `PAYSTACK_{SOLO,PRO,FIRM,AGENCY}_ANNUAL_PLAN_CODE`:
  codes of the eight plans created in Paystack **test mode** (test-mode plan codes differ from live ones)
- `APP_URL=https://lawmate-staging-api.onrender.com`
- `FRONTEND_URL=https://staging.lawmate.com.ng`
- `CORS_ORIGINS=["https://staging.lawmate.com.ng","https://lawmate-staging-web.onrender.com"]`

Frontend (`lawmate-staging-web`):

- `NEXT_PUBLIC_APP_ENV=staging`
- `NEXT_PUBLIC_API_URL=https://lawmate-staging-api.onrender.com`

Paystack test webhook URL: `https://lawmate-staging-api.onrender.com/webhooks/paystack`.

Free Render services sleep after 15 minutes idle, so the first request after a
pause takes about a minute.
