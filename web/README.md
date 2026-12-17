# ShelfSense web

Next.js (App Router) dashboard for ShelfSense. The browser only talks to this app; API calls go through a
backend-for-frontend proxy (`src/app/api/v1/[...path]`) that attaches the access token from an httpOnly cookie.

```bash
cp .env.example .env.local
npm install
npm run dev
```

The API must be running on `BACKEND_URL` (see `../backend`). Sign in with `demo@shelfsense.dev` after seeding demo data.

Checks: `npm run lint`, `npm run typecheck`, `npm run format:check`, `npm run build`.
