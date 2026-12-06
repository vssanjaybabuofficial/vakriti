# Vakriti secrets checklist

`.env` files hold **non-secret configuration only**. Every value below is a secret:

- **Cloud (staging, prod):** it lives in Google Secret Manager under the id shown. The backend reads it with `app.security.secrets` (`VAKRITI_SECRETS_BACKEND=gcp`, the default when `VAKRITI_ENV` is not `local`).
- **Local development:** put it in `Backend/.env.secrets.local`, which is gitignored. Start from `Backend/.env.secrets.local.example`. The file is read only when `VAKRITI_SECRETS_BACKEND=env`, which is the default when `VAKRITI_ENV=local`.

Locally you can leave every secret empty:

- Development fallbacks are used for the dev JWT, the portal client and webhook secrets, and the task token. They apply only when `VAKRITI_ENV=local`.
- WhatsApp and push run simulated.
- `VAKRITI_FAKE_LLM=true` runs the assistant without Gemini.

## Backend secrets

| Secret Manager id | Local env var | Used for | Needed when |
|---|---|---|---|
| `db-url` | `VAKRITI_DATABASE_URL` | Cloud SQL URL (`postgresql+asyncpg://…`) | Cloud |
| `gemini-api-key` | `GOOGLE_API_KEY` | Gemini through AI Studio | Only if `VAKRITI_USE_VERTEX=false` |
| `portal-client-secret` | `VAKRITI_PORTAL_CLIENT_SECRET` | Vakriti ↔ portal OAuth client (`vakriti-assistant`) | Always (must match the Portal) |
| `portal-webhook-secret` | `VAKRITI_PORTAL_WEBHOOK_SECRET` | HMAC check on `POST /webhooks/portal` | Always (must match the Portal) |
| `whatsapp-token` | `VAKRITI_WHATSAPP_TOKEN` | Meta Cloud API send | Real WhatsApp |
| `whatsapp-phone-id` | `VAKRITI_WHATSAPP_PHONE_ID` | Meta Cloud API send | Real WhatsApp |
| `whatsapp-app-secret` | `VAKRITI_WHATSAPP_APP_SECRET` | `X-Hub-Signature-256` webhook check | Real WhatsApp |
| `whatsapp-verify-token` | `VAKRITI_WHATSAPP_VERIFY_TOKEN` | Webhook subscription handshake | Real WhatsApp |
| `dev-jwt-secret` | `VAKRITI_DEV_JWT_SECRET` | HS256 dev-login tokens | Local dev only (`VAKRITI_AUTH_MODE=dev`) |
| `token-encryption-key` | `VAKRITI_TOKEN_ENCRYPTION_KEY` | Fernet key for portal refresh tokens | Only when `VAKRITI_TOKEN_KMS_KEY` is empty |
| `tasks-dev-token` | `VAKRITI_TASKS_DEV_TOKEN` | `X-Dev-Task` header on `/tasks/*` | Local dev only. Cloud uses OIDC from `VAKRITI_TASKS_SA`. |
| `ivr-stream-key` | `VAKRITI_IVR_STREAM_KEY` | `?key=` on the Twilio Media Streams URL (`wss://.../ws/ivr?key=...`) | When IVR is enabled. Local default `vakriti-local-ivr-key`. |

Generate a Fernet key with:

```
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

In production, set `VAKRITI_TOKEN_KMS_KEY` instead. Refresh tokens are then encrypted with Cloud KMS.

## Portal secrets (for the Portal builder)

`portal-session-secret`, `portal-client-secret`, `portal-webhook-secret` and `portal-db-url`. The client and webhook secrets must hold the same values as the backend's.

## Not secrets (keep them in `.env` / build config)

- Firebase web config values (`VITE_FIREBASE_*`, `EXPO_PUBLIC_FIREBASE_*`) are public identifiers.
- `google-services.json` is not a secret, but keep it out of git and store it as an EAS file secret.

## Creating a secret

```
printf '%s' "$VALUE" | gcloud secrets create portal-webhook-secret --data-file=-
gcloud secrets add-iam-policy-binding portal-webhook-secret \
  --member=serviceAccount:vakriti-api@$PROJECT.iam.gserviceaccount.com --role=roles/secretmanager.secretAccessor
```

`audit_env_file` logs a warning at start-up if a secret was left in `.env`.
