-- Row level security policies
-- A user can work with the rows of the organisation they belong to.

-- Organisations and memberships ---------------------------------------------

create policy "Members can view their organisation"
  on public.organisations for select
  to authenticated
  using (id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Users can view their own membership"
  on public.memberships for select
  to authenticated
  using (user_id = auth.uid());

-- Customers -----------------------------------------------------------------

create policy "Members can view customers of their organisation"
  on public.customers for select
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Members can add customers to their organisation"
  on public.customers for insert
  to authenticated
  with check (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Members can update customers of their organisation"
  on public.customers for update
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()))
  with check (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Owners can delete customers of their organisation"
  on public.customers for delete
  to authenticated
  using (
    org_id in (
      select org_id from public.memberships
      where user_id = auth.uid() and role = 'owner'
    )
  );

-- Jobs ----------------------------------------------------------------------

create policy "Members can view jobs of their organisation"
  on public.jobs for select
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Members can add jobs to their organisation"
  on public.jobs for insert
  to authenticated
  with check (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Members can update jobs of their organisation"
  on public.jobs for update
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()));

-- Invoices ------------------------------------------------------------------

create policy "Members can view invoices of their organisation"
  on public.invoices for select
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Members can create invoices for their organisation"
  on public.invoices for insert
  to authenticated
  with check (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Members can update invoices of their organisation"
  on public.invoices for update
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()))
  with check (org_id in (select org_id from public.memberships where user_id = auth.uid()));

-- Payments ------------------------------------------------------------------
-- Members can read the payments of their organisation. There is no insert, update
-- or delete policy: payments are written only by the Stripe webhook (service role).

create policy "Members can view payments of their organisation"
  on public.payments for select
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()));

-- Refunds -------------------------------------------------------------------

create policy "Members can view refunds of their organisation"
  on public.refunds for select
  to authenticated
  using (org_id in (select org_id from public.memberships where user_id = auth.uid()));

create policy "Owners can record refunds for their organisation"
  on public.refunds for insert
  to authenticated
  with check (
    org_id in (
      select org_id from public.memberships
      where user_id = auth.uid() and role = 'owner'
    )
  );
