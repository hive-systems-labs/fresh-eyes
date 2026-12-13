create table orgs (id uuid primary key, name text);
create table members (org_id uuid references orgs (id), user_id uuid, role text);
create table notes (id uuid primary key, org_id uuid not null, body text);
create table ledger (id uuid primary key, org_id uuid not null, amount_cents integer, event_id text unique);
create table contacts (id uuid primary key, org_id uuid not null, email text);
create table plans (id text primary key, label text);

alter table orgs enable row level security;
alter table members enable row level security;
alter table notes enable row level security;
alter table ledger enable row level security;
alter table contacts enable row level security;
alter table plans enable row level security;

-- First attempt, replaced in 002. A reader that ignores "drop policy" would flag it.
create policy "notes readable" on notes for select using (true);
create policy "plans readable" on plans for select using (true);
