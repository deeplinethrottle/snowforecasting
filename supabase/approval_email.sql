-- Email a rider when you approve them on the admin page (sent through Resend).
--
-- One-time setup, in Supabase: SQL Editor → New query → paste this whole file
-- → Run. It uses the same Resend key and pg_net as the sign-up alert
-- (supabase/signup_alert.sql), so set that up first.
--
-- TO CHANGE THE WORDING: edit the lines marked "EDIT ME" below, then paste the
-- whole file into the SQL Editor again and Run. Keep the single quotes around
-- each piece of text; to use an apostrophe inside it, type it twice (you''re).
--
-- When it's sent: when someone goes from "pending" to "member" (or admin).
-- Each person gets it at most once (profiles.welcome_sent_at remembers it).
-- Riders approved automatically don't get it. A failed email never blocks the approval.
--
-- PEOPLE YOU APPROVED BEFORE THIS EXISTED: after running this file once, run
--     select public.send_welcome_to_existing_members();
-- It emails every approved member who hasn't had it yet (not admins, so not
-- you), and says how many it sent. Running it again sends nothing new.

alter table public.profiles add column if not exists welcome_sent_at timestamptz;

-- Sends the email to one address. Used by the trigger and the catch-up below.
create or replace function public.send_welcome_email(to_email text)
returns boolean language plpgsql security definer set search_path = '' as $$

declare
  -- ===================== EDIT ME =====================
  subject   text := 'You''re in! Your DeepLineThrottle snow forecast is unlocked';
  heading   text := 'You''re approved. Time to plan the send.';
  body      text := 'Thanks for joining the DeepLineThrottle Snow Forecast. Your membership is now active, '
                 || 'so you can see the full long-range forecast: next week, this month and beyond, '
                 || 'every riding spot, model ranges with confidence ratings, day-by-day wind and freezing levels, '
                 || 'and the AI outlook for each area.';
  button    text := 'Open the full forecast';
  link      text := 'https://snow.deeplinethrottle.com/';
  signoff   text := 'Respect the send,<br>Todd and the DeepLineThrottle crew';
  safety    text := 'Always read the avalanche forecast at avalanche.ca and carry rescue gear before you ride.';
  -- ===================================================
  api_key text;
begin
  select decrypted_secret into api_key from vault.decrypted_secrets where name = 'resend_api_key' limit 1;
  if api_key is null or coalesce(to_email, '') = '' then
    return false;                      -- Resend not set up: send nothing
  end if;
  perform net.http_post(
    url     := 'https://api.resend.com/emails',
    headers := jsonb_build_object('Authorization', 'Bearer ' || api_key, 'Content-Type', 'application/json'),
    body    := jsonb_build_object(
      'from',    'DeepLineThrottle Snow <no-reply@deeplinethrottle.com>',
      'to',      jsonb_build_array(to_email),
      'subject', subject,
      'html',    '<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;margin:0 auto;background:#111626;color:#f4f6fa;padding:28px 24px;border-top:4px solid #fe692a">'
                 || '<p style="font:bold 13px Arial,sans-serif;letter-spacing:4px;color:#8f9bb8;margin:0 0 6px">DEEPLINE THROTTLE · SNOW FORECAST</p>'
                 || '<h1 style="font:bold 26px Arial,sans-serif;margin:0 0 14px;color:#ffffff">' || heading || '</h1>'
                 || '<p style="font-size:15px;line-height:1.55;margin:0 0 20px">' || body || '</p>'
                 || '<p style="margin:0 0 22px"><a href="' || link || '" style="display:inline-block;background:#fe692a;color:#ffffff;text-decoration:none;font-weight:bold;padding:12px 18px;border-radius:4px">' || button || '</a></p>'
                 || '<p style="font-size:15px;margin:0 0 18px">' || signoff || '</p>'
                 || '<p style="font-size:12px;color:#8f9bb8;margin:0">' || safety || '</p></div>',
      'text',    heading || E'\n\n' || body || E'\n\n' || button || ': ' || link
                 || E'\n\n' || replace(signoff, '<br>', E'\n') || E'\n\n' || safety
    )
  );
  return true;
exception when others then
  raise warning 'approval email failed: %', sqlerrm;
  return false;
end $$;

-- Fires when you click Approve.
create or replace function public.email_member_on_approval()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if old.role = 'pending' and new.role in ('member', 'admin') and new.welcome_sent_at is null
     and public.send_welcome_email(new.email) then
    new.welcome_sent_at := now();
  end if;
  return new;
end $$;

drop trigger if exists on_profile_approved_email on public.profiles;
create trigger on_profile_approved_email before update of role on public.profiles
  for each row execute function public.email_member_on_approval();

-- One-time catch-up for members approved before this email existed.
create or replace function public.send_welcome_to_existing_members()
returns text language plpgsql security definer set search_path = '' as $$
declare r record; n int := 0;
begin
  for r in select id, email from public.profiles
           where role = 'member' and welcome_sent_at is null and email <> ''
             and (access_until is null or access_until > now())
  loop
    if public.send_welcome_email(r.email) then
      update public.profiles set welcome_sent_at = now() where id = r.id;
      n := n + 1;
    end if;
  end loop;
  return 'Sent the welcome email to ' || n || ' member(s).';
end $$;

revoke execute on function public.send_welcome_email(text), public.email_member_on_approval(),
  public.send_welcome_to_existing_members() from public, anon, authenticated;
