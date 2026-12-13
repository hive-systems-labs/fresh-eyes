-- Hodwick schema
-- Organisations, members, customers, jobs, invoices, payments and refunds.

create extension if not exists "pgcrypto";

-- ---------------------------------------------------------------------------
-- Organisations and members
-- ---------------------------------------------------------------------------

create table public.organisations (
  id text primary key default ('org_' || replace(gen_random_uuid()::text, '-', '')),
  name text not null,
  created_at timestamptz not null default now()
);

create table public.memberships (
  user_id uuid not null references auth.users (id) on delete cascade,
  org_id text not null references public.organisations (id) on delete cascade,
  role text not null default 'staff' check (role in ('owner', 'staff')),
  created_at timestamptz not null default now(),
  primary key (user_id, org_id)
);

create index memberships_org_id_idx on public.memberships (org_id);

alter table public.organisations enable row level security;
alter table public.memberships enable row level security;

-- ---------------------------------------------------------------------------
-- Customers
-- ---------------------------------------------------------------------------

create table public.customers (
  id text primary key default ('cus_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  name text not null,
  email text,
  phone text,
  created_at timestamptz not null default now()
);

create index customers_org_id_idx on public.customers (org_id);

alter table public.customers enable row level security;

-- ---------------------------------------------------------------------------
-- Jobs
-- ---------------------------------------------------------------------------

create table public.jobs (
  id text primary key default ('job_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  customer_id text not null references public.customers (id) on delete restrict,
  title text not null,
  notes text,
  status text not null default 'scheduled'
    check (status in ('scheduled', 'in_progress', 'done', 'cancelled')),
  scheduled_for date,
  assigned_to uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now()
);

create index jobs_org_id_idx on public.jobs (org_id);
create index jobs_customer_id_idx on public.jobs (customer_id);

alter table public.jobs enable row level security;

-- ---------------------------------------------------------------------------
-- Invoices
-- ---------------------------------------------------------------------------

create table public.invoices (
  id text primary key default ('inv_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  customer_id text not null references public.customers (id) on delete restrict,
  job_id text references public.jobs (id) on delete set null,
  number text not null,
  subtotal_cents integer not null,
  tax_cents integer not null,
  total_cents integer not null,
  status text not null default 'draft'
    check (status in ('draft', 'sent', 'paid', 'void')),
  due_date date not null,
  paid_at timestamptz,
  created_at timestamptz not null default now(),
  unique (org_id, number)
);

create index invoices_org_id_idx on public.invoices (org_id);
create index invoices_status_due_idx on public.invoices (status, due_date);

alter table public.invoices enable row level security;

-- ---------------------------------------------------------------------------
-- Payments (written by the Stripe webhook)
-- ---------------------------------------------------------------------------

create table public.payments (
  id text primary key default ('pay_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  invoice_id text not null references public.invoices (id) on delete cascade,
  amount_cents integer not null,
  stripe_event_id text,
  stripe_payment_intent text,
  created_at timestamptz not null default now()
);

create index payments_invoice_id_idx on public.payments (invoice_id);
create index payments_org_id_idx on public.payments (org_id);

-- ---------------------------------------------------------------------------
-- Refunds (written by the refunds route)
-- ---------------------------------------------------------------------------

create table public.refunds (
  id text primary key default ('ref_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  invoice_id text not null references public.invoices (id) on delete cascade,
  amount_cents integer not null check (amount_cents > 0),
  stripe_refund_id text,
  created_by uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now()
);

create index refunds_invoice_id_idx on public.refunds (invoice_id);

alter table public.refunds enable row level security;

-- ---------------------------------------------------------------------------
-- API access
-- ---------------------------------------------------------------------------

grant usage on schema public to anon, authenticated, service_role;
grant all on all tables in schema public to anon, authenticated, service_role;
