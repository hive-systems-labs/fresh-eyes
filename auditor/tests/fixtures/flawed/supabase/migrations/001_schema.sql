-- Fixture schema. One table per row level security rule.
create table orgs (id uuid primary key, name text);
create table members (org_id uuid references orgs (id), user_id uuid, role text);
create table notes (id uuid primary key, org_id uuid not null, body text);
create table ledger (
  id uuid primary key,
  org_id uuid not null,
  amount numeric(12, 2)   -- a comment with a ; inside
);
create table contacts (id uuid primary key, org_id uuid not null, email text);
create table plans (id text primary key, label text);

alter table orgs enable row level security;
alter table members enable row level security;
alter table notes enable row level security;
alter table contacts enable row level security;
alter table plans enable row level security;

-- flaw: any signed-in user passes
create policy "notes readable" on notes
  for select to authenticated
  using (auth.role() = 'authenticated');

-- fine: a shared price list has no organisation column
create policy "plans readable" on plans for select using (true);

create policy "contacts select" on contacts for select
  using (org_id in (select org_id from members where user_id = auth.uid()));

-- flaw: the filter is right, the check accepts anything
create policy "contacts update" on contacts
  for update
  using (org_id in (select org_id from members where user_id = auth.uid()))
  with check (true);
