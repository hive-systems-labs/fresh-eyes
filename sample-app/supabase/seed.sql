-- Demo data for local development. Every name, address and number is invented.
--
-- Local development only: the three demo users are inserted straight into
-- auth.users so that the memberships below have something to reference.
-- They have no password and no identity row, so nobody can sign in as them
-- until a password is set from the local Supabase dashboard. Never run this
-- file against a hosted project.
--   owner_a  00000000-0000-4000-8000-00000000a001  owner@quillbrook-plumbing.test
--   staff_a  00000000-0000-4000-8000-00000000a002  staff@quillbrook-plumbing.test
--   owner_b  00000000-0000-4000-8000-00000000b001  owner@fennmoor-electrical.test

insert into auth.users
  (instance_id, id, aud, role, email, encrypted_password, email_confirmed_at, created_at, updated_at)
values
  ('00000000-0000-0000-0000-000000000000', '00000000-0000-4000-8000-00000000a001', 'authenticated', 'authenticated',
   'owner@quillbrook-plumbing.test', '', now(), now(), now()),
  ('00000000-0000-0000-0000-000000000000', '00000000-0000-4000-8000-00000000a002', 'authenticated', 'authenticated',
   'staff@quillbrook-plumbing.test', '', now(), now(), now()),
  ('00000000-0000-0000-0000-000000000000', '00000000-0000-4000-8000-00000000b001', 'authenticated', 'authenticated',
   'owner@fennmoor-electrical.test', '', now(), now(), now());

insert into public.organisations (id, name) values
  ('org_a', 'Quillbrook Plumbing'),
  ('org_b', 'Fennmoor Electrical');

insert into public.memberships (user_id, org_id, role) values
  ('00000000-0000-4000-8000-00000000a001', 'org_a', 'owner'),
  ('00000000-0000-4000-8000-00000000a002', 'org_a', 'staff'),
  ('00000000-0000-4000-8000-00000000b001', 'org_b', 'owner');

insert into public.customers (id, org_id, name, email, phone) values
  ('cus_a_1', 'org_a', 'Elm Street Cafe', 'accounts@elm-street-cafe.test', '+44 20 7946 0101'),
  ('cus_a_2', 'org_a', 'Millbrook Dental', 'office@millbrook-dental.test', '+44 20 7946 0102'),
  ('cus_a_3', 'org_a', 'Quarry Lane Nursery', 'hello@quarry-lane-nursery.test', '+44 20 7946 0103'),
  ('cus_b_1', 'org_b', 'Saltmarsh Bakery', 'orders@saltmarsh-bakery.test', '+44 20 7946 0201'),
  ('cus_b_2', 'org_b', 'Pier View Flats', 'manager@pier-view-flats.test', '+44 20 7946 0202'),
  ('cus_b_3', 'org_b', 'Tidewater Gym', 'frontdesk@tidewater-gym.test', '+44 20 7946 0203');

insert into public.jobs (id, org_id, customer_id, title, status, scheduled_for, assigned_to) values
  ('job_a_1', 'org_a', 'cus_a_1', 'Replace kitchen mixer tap', 'done', '2026-09-28', '00000000-0000-4000-8000-00000000a002'),
  ('job_a_2', 'org_a', 'cus_a_2', 'Install water softener', 'done', '2026-11-30', '00000000-0000-4000-8000-00000000a002'),
  ('job_a_3', 'org_a', 'cus_a_3', 'Fix leaking radiator valve', 'done', '2026-10-20', '00000000-0000-4000-8000-00000000a001'),
  ('job_a_4', 'org_a', 'cus_a_1', 'Annual boiler service', 'scheduled', '2027-01-12', '00000000-0000-4000-8000-00000000a002'),
  ('job_b_1', 'org_b', 'cus_b_1', 'Rewire oven circuit', 'done', '2026-10-02', '00000000-0000-4000-8000-00000000b001'),
  ('job_b_2', 'org_b', 'cus_b_2', 'Stairwell emergency lighting test', 'done', '2026-12-01', '00000000-0000-4000-8000-00000000b001'),
  ('job_b_3', 'org_b', 'cus_b_3', 'Replace distribution board', 'done', '2026-10-15', '00000000-0000-4000-8000-00000000b001'),
  ('job_b_4', 'org_b', 'cus_b_1', 'Fit extractor fan', 'scheduled', '2027-01-19', '00000000-0000-4000-8000-00000000b001');

insert into public.invoices
  (id, org_id, customer_id, job_id, number, subtotal_cents, tax_cents, total_cents, status, due_date, paid_at)
values
  ('inv_a_1', 'org_a', 'cus_a_1', 'job_a_1', 'QB-0001', 20000, 4200, 24200, 'paid', '2026-10-15', '2026-10-09T10:15:00Z'),
  ('inv_a_2', 'org_a', 'cus_a_2', 'job_a_2', 'QB-0002', 40000, 8400, 48400, 'sent', '2027-01-15', null),
  ('inv_a_3', 'org_a', 'cus_a_3', 'job_a_3', 'QB-0003', 12500, 2625, 15125, 'sent', '2026-11-10', null),
  ('inv_b_1', 'org_b', 'cus_b_1', 'job_b_1', 'FM-0001', 30000, 6300, 36300, 'paid', '2026-10-20', '2026-10-12T14:40:00Z'),
  ('inv_b_2', 'org_b', 'cus_b_2', 'job_b_2', 'FM-0002', 8000, 1680, 9680, 'sent', '2027-01-20', null),
  ('inv_b_3', 'org_b', 'cus_b_3', 'job_b_3', 'FM-0003', 50000, 10500, 60500, 'sent', '2026-11-05', null);

insert into public.payments (id, org_id, invoice_id, amount_cents, stripe_event_id, stripe_payment_intent, created_at) values
  ('pay_a_1', 'org_a', 'inv_a_1', 24200, 'evt_seed_a_1', 'pi_seed_a_1', '2026-10-09T10:15:00Z'),
  ('pay_b_1', 'org_b', 'inv_b_1', 36300, 'evt_seed_b_1', 'pi_seed_b_1', '2026-10-12T14:40:00Z');
