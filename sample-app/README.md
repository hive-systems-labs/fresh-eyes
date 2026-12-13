# Hodwick

Job and invoice management for small trade companies: customers, jobs, invoices, card payments and a
support assistant that answers questions about invoices.

This is an invented sample app. It exists only as the subject of the `fresh-eyes` review demo. It is
not a product, it has no users, and it is never run.

## Stack

- Next.js 14 (App Router, TypeScript)
- Supabase (Postgres, auth, row level security)
- Stripe Checkout for invoice payments

## Getting started

```bash
npm install
npx supabase db reset   # applies supabase/migrations and supabase/seed.sql
npm run dev
```

Environment variables are in `.env.local`.

## Structure

```
app/                  pages and API routes
  (dashboard)/        signed-in area: jobs, invoices, settings
  api/                route handlers (jobs, invoices, refunds, Stripe webhook, cron, assistant)
lib/
  supabase/           Supabase clients (browser, server, admin)
  auth/               session and organisation helpers
  billing/            invoice totals
  assistant/          support assistant: prompt, tools, runner
supabase/
  migrations/         schema and row level security policies
  seed.sql            demo data
```

## Roles

Every user belongs to one organisation as `owner` or `staff`. Staff manage customers and jobs.
Owners can also issue refunds and manage the team.

## Scheduled jobs

`GET /api/cron/reminders` runs every morning and emails customers whose invoices are overdue.
