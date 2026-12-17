# Deployment: Supabase + Render (free tiers)

```
GitHub ──► Render: shelfsense-web (Next.js)  ──►  Render: shelfsense-api (FastAPI)
   │                                                  │  DATABASE_APP_URL (shelfsense_app, RLS applies)
   └─► GitHub Actions "Database" workflow ──────────► Supabase Postgres  +  Supabase Auth
        migrations, demo seed, nightly refresh           DATABASE_URL (owner) lives only here
        (DATABASE_URL + DATABASE_APP_URL)
```

Why it is split this way:

- Render's free instances don't run pre-deploy commands, have 512 MB of RAM and 0.1 CPU, and
  sleep when idle. Migrations, seeding and scheduled forecast refreshes therefore run on GitHub's
  runners.
- The live API never holds the owner credentials. It only has the RLS-restricted
  `shelfsense_app` login.
- Supabase's direct database host is IPv6-only, and Render and GitHub runners connect over IPv4.
  Both connection strings must use Supabase's **session pooler**.

Use synthetic or properly authorised data only. Don't load real business data into a public demo.

You need about 30 minutes. Keep a scratch note open for the values marked ✎.

---

## 1. Supabase project

1. Create a project at supabase.com. Pick the region nearest your users (for Sri Lanka:
   Singapore, `ap-southeast-1`). Choose a strong database password and save it ✎ `DB_PASSWORD`.
2. Project Settings → API (or the **Connect** button), then save:
   - ✎ `SUPABASE_URL`: `https://<project-ref>.supabase.co`
   - ✎ `SUPABASE_ANON_KEY`: the **publishable** key (`sb_publishable_…`, Project Settings → API
     Keys). It's public by design. The legacy `anon` key also works, but Supabase is retiring
     legacy keys. Never copy a **secret** (`sb_secret_…`) or legacy **service_role** key anywhere
     in this setup.
   - Project Settings → **JWT Keys**: the current key should be an asymmetric one (ECC P-256 or
     RSA). If it says **Legacy HS256 (shared secret)**, create a standby ECC (P-256) key and
     **rotate** to it. The API then verifies sign-ins through the project's public JWKS and never
     needs a shared secret.
3. **Connect → Session pooler**, then save the connection string. It looks like:
   `postgresql://postgres.<project-ref>:[YOUR-PASSWORD]@aws-0-<region>.pooler.supabase.com:5432/postgres`

### Create the runtime role

Generate a password with letters and digits only (no characters that need URL-encoding). For
example, run `openssl rand -hex 24` on your machine. Save it as ✎ `APP_DB_PASSWORD`.

In **SQL Editor**, run this with your password in place of the placeholder:

```sql
CREATE ROLE shelfsense_app LOGIN PASSWORD 'APP_DB_PASSWORD_HERE'
  NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
```

This is `database/roles.sql`. The role doesn't own the tables and cannot bypass Row Level Security.
Create it **before** the first migration, which grants it table access.

### Build the two connection strings

Use the session-pooler host from step 3, and add `+psycopg` and `?sslmode=require`:

```
✎ DATABASE_URL     = postgresql+psycopg://postgres.<project-ref>:<DB_PASSWORD>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
✎ DATABASE_APP_URL = postgresql+psycopg://shelfsense_app.<project-ref>:<APP_DB_PASSWORD>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
```

Note the `.<project-ref>` suffix on **both** user names. Without it the pooler answers
"Tenant or user not found". If `DB_PASSWORD` contains `@ : / ? # %`, URL-encode it, or reset it
to a letters-and-digits password.

### Auth settings

- Authentication → Sign In / Providers: keep **Email** enabled. Turn **off** "Allow new users to
  sign up", because users are added by you, not by the public.
- Authentication → Users → **Add user** → "Create new user" with an email and password, and tick
  "Auto Confirm User". Save ✎ `OWNER_EMAIL` and the user's **UID** ✎ `OWNER_USER_ID`.

## 2. GitHub: secrets and the database workflow

In the repository: **Settings → Environments → New environment** named `production`. Then:

| Where | Name | Value |
| --- | --- | --- |
| `production` environment → Environment secrets | `DATABASE_URL` | ✎ owner session-pooler string |
| `production` environment → Environment secrets | `DATABASE_APP_URL` | ✎ `shelfsense_app` session-pooler string |
| Settings → Secrets and variables → Actions → **Variables** (repository) | `SUPABASE_URL` | ✎ `https://<project-ref>.supabase.co` |

Then go to **Actions → Database → Run workflow**:

1. **task: `migrate`**. This creates the schema, RLS policies and grants, and revokes Supabase's
   `anon` and `authenticated` API roles from every application table (migration `0004`).
2. **task: `seed-demo`**, with `owner_email` = ✎ `OWNER_EMAIL` and `owner_user_id` =
   ✎ `OWNER_USER_ID`. This creates a demo business owned by your Supabase user, imports
   synthetic data through the real ETL (120 products × 3 branches × 480 days) and trains all
   models. It takes about 3 to 5 minutes. The log prints `Business <uuid> for <email>`: save
   ✎ `BUSINESS_ID`.

   Skip this step for a real business: sign in, create the business in Settings and import your
   own files.

## 3. Render: API and web

1. render.com → **New → Blueprint** → connect GitHub → pick this repo. Render reads
   `render.yaml` and proposes two free web services, `shelfsense-api` and `shelfsense-web`.
2. Fill in the values it asks for:

   **shelfsense-api**

   | Key | Value |
   | --- | --- |
   | `SUPABASE_URL` | ✎ `SUPABASE_URL` |
   | `DATABASE_APP_URL` | ✎ `DATABASE_APP_URL` (the restricted role, **not** the owner) |
   | `CORS_ORIGINS` | `["https://shelfsense-web.onrender.com"]` (fix it in step 4 if Render picks another URL) |
   | `LLM_API_BASE`, `LLM_MODEL`, `LLM_API_KEY` | Leave empty unless you have an OpenAI-compatible endpoint. The assistant works without one |

   **shelfsense-web**

   | Key | Value |
   | --- | --- |
   | `BACKEND_URL` | `https://shelfsense-api.onrender.com` (fix it in step 4 if different) |
   | `SUPABASE_URL` | ✎ `SUPABASE_URL` |
   | `SUPABASE_ANON_KEY` | ✎ `SUPABASE_ANON_KEY` |

   The blueprint already sets `APP_ENV=production`, `AUTH_MODE=supabase` and a generated
   `LOCAL_JWT_SECRET`.
3. **Apply.** The first Docker builds take several minutes.
4. Check the real service URLs at the top of each service page. If they differ from the defaults,
   update `CORS_ORIGINS` (API) and `BACKEND_URL` (web). Saving an environment variable redeploys
   the service.

## 4. Check it works

1. `https://<api>/health` returns `{"status":"ok"}`. The first request after idle can take about a
   minute while the free instance wakes. `/docs` and `/openapi.json` return 404 in production, as intended.
2. Open `https://<web>/`. You should land on the sign-in page. Sign in with ✎ `OWNER_EMAIL` and the
   password you set.
3. You should see the demo business, with the shelf wall, KPIs, reorders and the assistant.

If sign-in fails:

| Symptom | Likely cause |
| --- | --- |
| "Invalid login credentials" | Wrong password, or the user isn't confirmed (Supabase → Users) |
| Signed in but no business | `owner_user_id` in the seed run wasn't this user's UID. Re-run `seed-demo` with the right UID |
| 502 or "service unavailable" on every page | API asleep or crashed. Check the API's Logs on Render. A startup error naming a setting means a missing env var |
| API log: `Tenant or user not found` | The connection-string user name is missing `.<project-ref>` |
| API log: `password authentication failed for user "shelfsense_app"` | Password mismatch between the `CREATE ROLE` and `DATABASE_APP_URL` |

## 5. Operating it

- **New migrations**: after merging code that adds one, run **Database → migrate** before or right
  after Render redeploys.
- **Nightly forecast refresh**: add a repository **variable** `REFRESH_BUSINESS_ID` =
  ✎ `BUSINESS_ID`. The workflow then refreshes forecasts every night at 01:47 Sri Lanka time on
  GitHub's runner. You can also run **Database → refresh-forecasts** by hand.
- **"Refresh forecasts" button**: it works on the free instance (measured peak ≈ 430 MB for the
  full demo, against a 512 MB limit), but it is slow on 0.1 CPU and leaves little memory headroom.
  Prefer the workflow for large datasets.
- **Free-tier sleep**: Render free services sleep after inactivity, and Supabase pauses free
  projects that see no activity for a while (about a week). The nightly refresh queries the
  database every day, but check Supabase's current policy if the demo must stay up.
- **Adding people**: create them in Supabase → Authentication → Users. They sign in once, then an
  admin adds them in ShelfSense → Settings → Members.

## Mobile (Expo)

Set these in `mobile/.env` or as EAS environment variables. Everything prefixed `EXPO_PUBLIC_` is
bundled into the app, so use public values only:

```
EXPO_PUBLIC_API_URL=https://<api>
EXPO_PUBLIC_AUTH_MODE=supabase
EXPO_PUBLIC_SUPABASE_URL=https://<project-ref>.supabase.co
EXPO_PUBLIC_SUPABASE_ANON_KEY=<anon key>
```

Run `npx expo start` with Expo Go, or build with `npx eas-cli build --platform android --profile
preview`. Release builds refuse a non-`https` API URL.

## Alternatives

- **Web on Vercel**: import the repo with root directory `web` and the same three web variables.
  Then put the Vercel URL in the API's `CORS_ORIGINS`.
- **Self-hosting**: `docker-compose.yml` runs everything on one machine with local auth. Its ports
  bind to `127.0.0.1`, so put a TLS reverse proxy in front, and switch to
  `AUTH_MODE=supabase` / `APP_ENV=production` for real users.
