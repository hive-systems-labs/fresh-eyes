drop policy if exists "notes readable" on notes;
create policy "notes readable" on notes
  for select to authenticated
  using (org_id in (select org_id from members where user_id = auth.uid()));

create policy "ledger readable" on public.ledger for select
  using (exists (select 1 from members m where m.org_id = ledger.org_id and m.user_id = auth.uid()));

create policy "contacts select" on contacts for select
  using (org_id in (select org_id from members where user_id = auth.uid()));

-- No "with check": Postgres then applies the "using" expression to the new row as well.
create policy "contacts update" on contacts
  for update
  using (org_id in (select org_id from members where user_id = auth.uid()));

create policy "notes update" on notes
  for update
  using (org_id in (select org_id from members where user_id = auth.uid()))
  with check (org_id in (select org_id from members where user_id = auth.uid()));
