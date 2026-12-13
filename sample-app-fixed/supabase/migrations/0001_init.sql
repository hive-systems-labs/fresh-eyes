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
  created_at timestamptz not null default now(),
  -- Target of the composite foreign keys below: a job or an invoice can only
  -- point at a customer of its own organisation.
  unique (org_id, id)
);

create index customers_org_id_idx on public.customers (org_id);

alter table public.customers enable row level security;

-- ---------------------------------------------------------------------------
-- Jobs
-- ---------------------------------------------------------------------------

create table public.jobs (
  id text primary key default ('job_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  customer_id text not null,
  title text not null,
  notes text,
  status text not null default 'scheduled'
    check (status in ('scheduled', 'in_progress', 'done', 'cancelled')),
  scheduled_for date,
  assigned_to uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  unique (org_id, id),
  -- Foreign key checks are not subject to row level security, so the key itself
  -- carries the organisation.
  foreign key (org_id, customer_id) references public.customers (org_id, id) on delete restrict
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
  customer_id text not null,
  job_id text,
  number text not null,
  subtotal_cents integer not null,
  tax_cents integer not null,
  total_cents integer not null,
  status text not null default 'draft'
    check (status in ('draft', 'sent', 'paid', 'void')),
  due_date date not null,
  paid_at timestamptz,
  -- Set by the reminder job on every attempt, whether or not the email went out.
  last_reminder_attempt_at timestamptz,
  created_at timestamptz not null default now(),
  unique (org_id, number),
  unique (org_id, id),
  check (total_cents = subtotal_cents + tax_cents),
  foreign key (org_id, customer_id) references public.customers (org_id, id) on delete restrict,
  -- Deleting a job clears job_id only; org_id stays (column list needs Postgres 15 or later).
  foreign key (org_id, job_id) references public.jobs (org_id, id) on delete set null (job_id)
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
  invoice_id text not null,
  amount_cents integer not null,
  stripe_event_id text unique,
  stripe_payment_intent text,
  created_at timestamptz not null default now(),
  foreign key (org_id, invoice_id) references public.invoices (org_id, id) on delete cascade
);

create index payments_invoice_id_idx on public.payments (invoice_id);
create index payments_org_id_idx on public.payments (org_id);

alter table public.payments enable row level security;

-- Stripe event ids that have been processed. The webhook records each id once,
-- so a repeated delivery of the same event changes nothing.
-- Row level security is enabled with no policies: only the service role reads or writes it.
create table public.stripe_events (
  id text primary key,
  type text not null,
  received_at timestamptz not null default now()
);

alter table public.stripe_events enable row level security;

-- Records a card payment for an invoice exactly once per Stripe event.
-- Runs in one transaction: either the event, the payment and the invoice status
-- are all written, or none of them is. Returns 'recorded', 'duplicate',
-- 'invoice_not_found' or 'amount_mismatch'.
create or replace function public.record_payment(
  p_event_id text,
  p_event_type text,
  p_invoice_id text,
  p_amount_cents integer,
  p_payment_intent text
) returns text
language plpgsql
security invoker
set search_path = public
as $$
declare
  v_org_id text;
  v_total_cents integer;
begin
  select org_id, total_cents into v_org_id, v_total_cents
  from public.invoices
  where id = p_invoice_id
  for update;

  if v_org_id is null then
    return 'invoice_not_found';
  end if;

  -- The amount Stripe collected must be the invoice total, to the cent.
  if p_amount_cents is distinct from v_total_cents then
    return 'amount_mismatch';
  end if;

  insert into public.stripe_events (id, type)
  values (p_event_id, p_event_type)
  on conflict (id) do nothing;

  if not found then
    return 'duplicate';
  end if;

  insert into public.payments (org_id, invoice_id, amount_cents, stripe_event_id, stripe_payment_intent)
  values (v_org_id, p_invoice_id, p_amount_cents, p_event_id, p_payment_intent);

  update public.invoices
  set status = 'paid', paid_at = now()
  where id = p_invoice_id;

  return 'recorded';
end;
$$;

revoke all on function public.record_payment(text, text, text, integer, text) from public, anon, authenticated;
grant execute on function public.record_payment(text, text, text, integer, text) to service_role;

-- ---------------------------------------------------------------------------
-- Refunds (written by the refunds route)
-- ---------------------------------------------------------------------------

create table public.refunds (
  id text primary key default ('ref_' || replace(gen_random_uuid()::text, '-', '')),
  org_id text not null references public.organisations (id) on delete cascade,
  invoice_id text not null,
  amount_cents integer not null check (amount_cents > 0),
  stripe_refund_id text,
  created_by uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  foreign key (org_id, invoice_id) references public.invoices (org_id, id) on delete cascade
);

create index refunds_invoice_id_idx on public.refunds (invoice_id);

alter table public.refunds enable row level security;

-- ---------------------------------------------------------------------------
-- API access
-- ---------------------------------------------------------------------------
-- Least privilege. A grant says which commands a role may run at all; the row
-- level security policies in 0002_policies.sql then say on which rows.
-- Nothing is granted to anon: every table here belongs to a tenant.

revoke all on all tables in schema public from anon, authenticated;

grant usage on schema public to authenticated, service_role;

-- Signed-in users, through the Data API and the session client.
grant select on public.organisations, public.memberships to authenticated;
grant select, insert, update, delete on public.customers to authenticated;
grant select, insert, update on public.jobs to authenticated;
grant select, insert, update on public.invoices to authenticated;
grant select on public.payments to authenticated;
grant select, insert on public.refunds to authenticated;

-- Server routes that use the service role: the Stripe webhook (record_payment),
-- the reminder job, the assistant tools and the team list.
grant select on public.memberships, public.customers to service_role;
grant select, update on public.invoices to service_role;
grant select, insert on public.payments, public.stripe_events, public.refunds to service_role;
