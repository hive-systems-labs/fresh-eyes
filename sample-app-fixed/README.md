# Hodwick (after the fixes)

Job and invoice management for small trade companies: customers, jobs, invoices, card payments and a
support assistant that answers questions about invoices.

This is an invented sample app. It exists only as the subject of the `fresh-eyes` review demo. It is
not a product, it has no users, and it is never run. This folder is the same app as `sample-app/`
after the findings of the first review were fixed, so that the review can be run again.

## Stack

- Next.js 14 (App Router, TypeScript)
- Supabase (Postgres, auth, row level security)
- Stripe Checkout for invoice payments

## Getting started

```bash
npm install
cp .env.example .env.local   # then fill in the values; .env.local is ignored by git
npx supabase db reset        # applies supabase/migrations and supabase/seed.sql
npm run dev
```

## Structure

```
app/                  pages and API routes
  (dashboard)/        signed-in area: jobs, invoices, settings
  api/                route handlers (jobs, invoices, refunds, Stripe webhook, cron, assistant)
lib/
  supabase/           Supabase clients (browser, server, admin; the admin client is server only)
  auth/               session and organisation helpers
  billing/            invoice totals, in integer cents
  assistant/          support assistant: prompts, tools, runner
supabase/
  migrations/         schema and row level security policies
  seed.sql            demo data
```

## Roles

Every user belongs to one organisation as `owner` or `staff`. Staff manage customers and jobs.
Owners can also issue refunds and see the team. The role is always read from the membership on the
server, never from the request.

## Scheduled jobs

`GET /api/cron/reminders` runs every morning and emails customers whose invoices are overdue. The
scheduler must send `Authorization: Bearer <CRON_SECRET>`. Each run handles at most 50 invoices and
stops starting new emails after 45 seconds.

## Notes on the fixes

- The secrets that were committed in `.env.local` must be treated as leaked: removing the file is
  not enough. Rotate the Supabase service role key, the Stripe keys and webhook secret, and the mail
  and assistant keys, and remove the file from the git history.
- The two migrations were edited in place so that this folder can be compared with `sample-app/`
  file by file. On a database that already exists, the same changes would ship as a new migration.
- The assistant now runs prompt v3 (`lib/assistant/prompt.v3.md`). Prompt versions are compared with
  the eval cases in `evals/cases.json` at the root of the repository before one is put live.

## Known and accepted for now

- **No rate limit on `/api/assistant` or on sign-in.** A signed-in user can call the assistant as
  often as they like, which can run up the bill of the model provider, and sign-in attempts are
  limited only by the defaults of the auth provider. Accepted for now: the app has few users and a
  rate limiter needs a shared store that is not part of the stack yet. To be revisited before the
  app is opened to self-service sign-up.
