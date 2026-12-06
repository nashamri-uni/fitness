# Authentication and deployment

[Back to the FitPlanner README](../README.md)

## Password accounts

Registration requires a unique username, an available email address and a password. Sign in with your username or email. In **Profile → Account security**, you can change your password or verify a new email address when SMTP is configured. Django handles password hashing and sessions. An administrator can reset an account password with `uv run python manage.py changepassword USERNAME` from `app/`.

## Google sign-in for local development

Google sign-in is optional. From [Google Auth Platform](https://support.google.com/cloud/answer/15544987), configure a Google Cloud project for FitPlanner.

1. In **Branding**, enter the app name, support email and developer contact details.
2. In **Audience**, choose **External** and use **Testing** for local trials. Add the Google accounts that will sign in under **Test users**. For a workspace-restricted app, use the audience allowed by your organization.
3. In **Data Access**, use the `openid`, `email` and `profile` identity scopes.
4. In **Clients**, create a **Web application** OAuth client. Add the exact authorized redirect URI below.

   ```text
   http://127.0.0.1:8000/accounts/google/login/callback/
   ```

   If you use `localhost`, also register `http://localhost:8000/accounts/google/login/callback/` and use that host throughout the browser flow. Match the redirect URI to your development port if you change it.
5. From `app/`, copy [`.env.example`](../app/.env.example) to `.env` and fill in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Exported environment variables take precedence. Keep the client secret out of source control, client-side code and logs.
6. Install the [locked dependencies](../README.md#quick-start), back up any existing database, and run `uv run python manage.py migrate`. Start the server with `uv run python manage.py runserver`.
7. Visit `/accounts/login/` and select **Continue with Google**. The button appears once both credentials are configured. New Google users complete a FitPlanner profile before reaching the dashboard. To connect an existing account, sign in with its password and open **Profile → Account security**.

FitPlanner validates OAuth state, uses PKCE, and checks the signed Google identity token and its verified email. It connects accounts using Google's stable subject identifier. For password accounts, connecting or disconnecting Google requires password confirmation. A Google-only account can set a password after a recent Google sign-in and then use it to confirm disconnection.

[Google's web-server OAuth flow](https://developers.google.com/identity/protocols/oauth2/web-server) · [Google branding guidelines](https://developers.google.com/identity/branding-guidelines) · [django-allauth Google provider](https://docs.allauth.org/en/latest/socialaccount/providers/google.html)

## Upgrading a database with legacy email addresses

Back up SQLite before migration. [`accounts.0003_authentication_identity`](../app/accounts/migrations/0003_authentication_identity.py) preserves user IDs and stored email addresses. It adds a profile-completion flag and uses an index and triggers to guard inserts and updates of email addresses on SQLite. Existing blank or shared addresses are preserved, and already-used legacy addresses stay reserved. Affected users can still use an unambiguous username. An identifier that matches more than one account is rejected.

To find duplicates without listing email addresses, run this read-only query against the backed-up database.

```sql
SELECT group_concat(id) AS account_ids, COUNT(*) AS accounts
FROM accounts_user
WHERE trim(email) <> ''
GROUP BY lower(trim(email))
HAVING COUNT(*) > 1;
```

Identify the legitimate address owner and have the other authenticated users verify distinct addresses in **Account security → Change email address**. The flow requires their current password and a 15-minute confirmation link sent to the new address. Set the SMTP variables in [`.env.example`](../app/.env.example) to enable email changes. If an affected username is itself ambiguous, use an administrator-assisted ownership check before updating the account.

The migration reports account IDs for legacy non-ASCII email addresses. Verify the addresses and normalize their domains to ASCII IDNA form before migrating. Future migrations that rebuild the SQLite user table must reinstall its email triggers and index.

## Deployment settings

- Use HTTPS and a separate production OAuth client with the matching HTTPS callback URL.
- Set `DJANGO_DEBUG=false`, a private `DJANGO_SECRET_KEY` and the exact `DJANGO_ALLOWED_HOSTS`. Production mode enables HTTPS redirects and secure session and CSRF cookies.
- If a trusted TLS proxy overwrites the incoming header, set `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` in production settings. Configure `ALLAUTH_TRUSTED_PROXY_COUNT` only for trusted forwarding hops that control the forwarded IP chain so rate limits use the real client address.
- Use a shared cache for login rate limits when running multiple workers. `DJANGO_CACHE_LOCATION` accepts a Redis URL when the production environment includes the `redis` Python client.
- Configure authenticated SMTP for verified email changes. Exclude OAuth callback query strings and email confirmation URLs from access logs.
