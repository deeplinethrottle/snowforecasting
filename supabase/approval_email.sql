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
-- When it's sent: only when someone goes from "pending" to "member" (or admin)
-- for the first time. Riders approved automatically, restored after a block,
-- or changed later don't get it again. A failed email never blocks the approval.

create or replace function public.email_member_on_approval()
returns trigger language plpgsql security definer set search_path = '' as $$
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
  if not (old.role = 'pending' and new.role in ('member', 'admin') and old.approved_at is null) then
    return new;
  end if;
  select decrypted_secret into api_key from vault.decrypted_secrets where name = 'resend_api_key' limit 1;
  if api_key is null or coalesce(new.email, '') = '' then
    return new;                        -- Resend not set up: approve quietly
  end if;
  perform net.http_post(
    url     := 'https://api.resend.com/emails',
    headers := jsonb_build_object('Authorization', 'Bearer ' || api_key, 'Content-Type', 'application/json'),
    body    := jsonb_build_object(
      'from',    'DeepLineThrottle Snow <no-reply@deeplinethrottle.com>',
      'to',      jsonb_build_array(new.email),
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
  return new;
exception when others then
  raise warning 'approval email failed: %', sqlerrm;
  return new;
end $$;

revoke execute on function public.email_member_on_approval() from public, anon, authenticated;

drop trigger if exists on_profile_approved_email on public.profiles;
create trigger on_profile_approved_email after update of role on public.profiles
  for each row execute function public.email_member_on_approval();
