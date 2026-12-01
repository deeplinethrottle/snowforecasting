-- DeepLineThrottle Snow Forecast: members area.
-- Paste this whole file into Supabase → SQL Editor → New query → Run.
-- Safe to run again: it only creates what is missing and replaces functions.
--
-- What it sets up
--   profiles        one row per signed-in person: role (pending/member/admin/blocked),
--                   plan (for paid tiers later), email-consent record
--   app_settings    auto_approve (false = you approve every new sign-up)
--   storage         private bucket "members" (detailed forecasts, members can read)
--                   private bucket "backend" (the forecast database, server only)
--   functions       has_member_access(), admin_* actions, delete_my_account()
--
-- Who can see the detailed forecasts is decided in ONE place:
-- public.has_member_access(). When paid plans arrive, change that function
-- (for example: role = 'member' AND plan = 'pro' AND access_until > now()).

-- ---------- Tables ----------
create table if not exists public.profiles (
  id              uuid primary key references auth.users (id) on delete cascade,
  email           text not null,
  role            text not null default 'pending'
                  check (role in ('pending', 'member', 'admin', 'blocked')),
  plan            text not null default 'free',        -- 'free' now; e.g. 'pro' once Stripe is added
  access_until    timestamptz,                           -- null = no expiry; set by billing later
  stripe_customer_id text,                               -- reserved for Stripe
  email_opt_in    boolean not null default false,        -- CASL: express consent to snow-alert emails
  email_opt_in_at timestamptz,
  note            text,                                  -- your private admin note
  created_at      timestamptz not null default now(),
  approved_at     timestamptz,
  last_seen_at    timestamptz
);

create table if not exists public.app_settings (
  key   text primary key,
  value jsonb not null
);
insert into public.app_settings (key, value) values ('auto_approve', 'false')
on conflict (key) do nothing;

alter table public.profiles enable row level security;
alter table public.app_settings enable row level security;

-- Nobody writes these tables directly from the browser; changes go through
-- the functions below, which check who is asking.
revoke insert, update, delete on public.profiles from anon, authenticated;
revoke insert, update, delete on public.app_settings from anon, authenticated;
revoke select on public.app_settings from anon;
-- Newer Supabase projects don't expose new tables automatically, so grant
-- read access explicitly (row level security below still limits each row).
grant usage on schema public to authenticated;
grant select on public.profiles, public.app_settings to authenticated;

-- ---------- Helper checks ----------
create or replace function public.is_admin()
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.profiles where id = auth.uid() and role = 'admin');
$$;

create or replace function public.has_member_access()
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.profiles
    where id = auth.uid()
      and role in ('member', 'admin')
      and (access_until is null or access_until > now())
  );
$$;

-- ---------- Row level security ----------
drop policy if exists "read own profile or admin reads all" on public.profiles;
create policy "read own profile or admin reads all" on public.profiles
  for select to authenticated using (id = auth.uid() or public.is_admin());

drop policy if exists "signed-in users read settings" on public.app_settings;
create policy "signed-in users read settings" on public.app_settings
  for select to authenticated using (true);

-- ---------- New sign-ups get a profile ----------
create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = '' as $$
declare auto boolean;
begin
  select coalesce((value)::boolean, false) into auto from public.app_settings where key = 'auto_approve';
  insert into public.profiles (id, email, role, approved_at)
  values (new.id, coalesce(new.email, ''),
          case when auto then 'member' else 'pending' end,
          case when auto then now() end)
  on conflict (id) do nothing;
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------- Things a member can do for themselves ----------
create or replace function public.touch_last_seen()
returns void language sql security definer set search_path = '' as $$
  update public.profiles set last_seen_at = now() where id = auth.uid();
$$;

create or replace function public.set_email_opt_in(opt_in boolean)
returns void language sql security definer set search_path = '' as $$
  update public.profiles
     set email_opt_in = opt_in, email_opt_in_at = now()
   where id = auth.uid();
$$;

-- Privacy: anyone can delete their own account and everything stored about them.
create or replace function public.delete_my_account()
returns void language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  delete from auth.users where id = auth.uid();   -- profile row goes with it (cascade)
end $$;

-- ---------- Admin actions (checked: caller must be an admin) ----------
create or replace function public.admin_set_role(target uuid, new_role text)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if new_role not in ('pending', 'member', 'admin', 'blocked') then raise exception 'unknown role %', new_role; end if;
  if target = auth.uid() and new_role <> 'admin'
     and (select count(*) from public.profiles where role = 'admin') <= 1 then
    raise exception 'you are the only admin; make someone else admin first';
  end if;
  update public.profiles
     set role = new_role,
         approved_at = case when new_role in ('member', 'admin') then coalesce(approved_at, now()) else approved_at end
   where id = target;
end $$;

create or replace function public.admin_set_plan(target uuid, new_plan text, until timestamptz default null)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.profiles set plan = new_plan, access_until = until where id = target;
end $$;

create or replace function public.admin_set_note(target uuid, new_note text)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  update public.profiles set note = new_note where id = target;
end $$;

create or replace function public.admin_delete_user(target uuid)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if target = auth.uid() then raise exception 'use delete_my_account for yourself'; end if;
  delete from auth.users where id = target;
end $$;

create or replace function public.admin_set_auto_approve(enabled boolean)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  insert into public.app_settings (key, value) values ('auto_approve', to_jsonb(enabled))
  on conflict (key) do update set value = excluded.value;
end $$;

revoke execute on function public.handle_new_user() from public, anon, authenticated;
revoke execute on function public.touch_last_seen(), public.set_email_opt_in(boolean), public.delete_my_account(),
  public.admin_set_role(uuid, text), public.admin_set_plan(uuid, text, timestamptz), public.admin_set_note(uuid, text),
  public.admin_delete_user(uuid), public.admin_set_auto_approve(boolean) from public, anon;
grant execute on function public.touch_last_seen(), public.set_email_opt_in(boolean), public.delete_my_account(),
  public.admin_set_role(uuid, text), public.admin_set_plan(uuid, text, timestamptz), public.admin_set_note(uuid, text),
  public.admin_delete_user(uuid), public.admin_set_auto_approve(boolean), public.is_admin(), public.has_member_access()
  to authenticated;

-- ---------- Storage ----------
insert into storage.buckets (id, name, public) values ('members', 'members', false)
on conflict (id) do update set public = false;
insert into storage.buckets (id, name, public) values ('backend', 'backend', false)
on conflict (id) do update set public = false;

-- Members (and admins) may read the detailed forecast files. Nobody but the
-- collector (service key, which bypasses these rules) can write them.
-- The "backend" bucket has no policy at all, so only the collector can reach it.
drop policy if exists "members read detailed forecasts" on storage.objects;
create policy "members read detailed forecasts" on storage.objects
  for select to authenticated
  using (bucket_id = 'members' and public.has_member_access());
