-- Move newsletter send state off email_prefs so a signed-in reader cannot
-- reset last_sent_week by UPDATE, DELETE+INSERT, or upsert.
-- Run in the Supabase SQL editor. Do not apply from this repo automatically.

create table if not exists public.email_send_state (
  user_id uuid primary key references auth.users on delete cascade,
  last_sent_week text,
  updated_at timestamptz not null default now()
);

insert into public.email_send_state (user_id, last_sent_week, updated_at)
select user_id, last_sent_week, coalesce(updated_at, now())
from public.email_prefs
where last_sent_week is not null
on conflict (user_id) do update
  set last_sent_week = excluded.last_sent_week,
      updated_at = excluded.updated_at
  where public.email_send_state.last_sent_week is null;

alter table public.email_send_state enable row level security;

-- No policies for anon/authenticated: clients cannot read or write send state.
revoke all on table public.email_send_state from public, anon, authenticated;
grant all on table public.email_send_state to service_role;

-- Keep last_sent_week on email_prefs until the weekly mailer reads the new table.
-- After that deploy, drop the client-writable column:
--   alter table public.email_prefs drop column if exists last_sent_week;
