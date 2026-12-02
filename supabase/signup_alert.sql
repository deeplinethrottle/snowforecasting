-- Email every admin when someone signs up (sent through Resend).
--
-- One-time setup, in Supabase:
--   1. Database → Extensions: turn on "pg_net".
--   2. SQL Editor: store your Resend API key (the same kind of key used for
--      SMTP; a separate "Sending access" key is best) in the encrypted vault:
--        select vault.create_secret('re_YOUR_KEY', 'resend_api_key');
--   3. SQL Editor: paste this whole file and Run. Safe to run again.
--
-- Who gets the email: every profile with role 'admin'.
-- A failed email never blocks a sign-up: pg_net sends in the background and
-- any error here is only logged.

create or replace function public.notify_admins_of_signup()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  api_key text;
  admins  text[];
  who     text := replace(replace(new.email, '<', ''), '>', '');
  status  text := case when new.role = 'pending' then 'is waiting for your approval'
                       else 'was approved automatically' end;
begin
  select decrypted_secret into api_key from vault.decrypted_secrets where name = 'resend_api_key' limit 1;
  select array_agg(email) into admins from public.profiles where role = 'admin' and email <> '';
  if api_key is null or admins is null then
    return new;                        -- not set up yet, or no admin: skip quietly
  end if;
  perform net.http_post(
    url     := 'https://api.resend.com/emails',
    headers := jsonb_build_object('Authorization', 'Bearer ' || api_key, 'Content-Type', 'application/json'),
    body    := jsonb_build_object(
      'from',    'DeepLineThrottle Snow <no-reply@deeplinethrottle.com>',
      'to',      to_jsonb(admins),
      'subject', 'New sign-up: ' || who,
      'html',    '<p><b>' || who || '</b> just signed up for the snow forecast and ' || status || '.</p>'
                 || '<p><a href="https://snow.deeplinethrottle.com/admin.html">Open the members admin page</a></p>'
                 || '<p style="color:#888;font-size:12px">You get this because you are an admin of snow.deeplinethrottle.com.</p>',
      'text',    who || ' just signed up for the snow forecast and ' || status
                 || E'.\n\nMembers admin: https://snow.deeplinethrottle.com/admin.html'
    )
  );
  return new;
exception when others then
  raise warning 'sign-up alert email failed: %', sqlerrm;
  return new;
end $$;

revoke execute on function public.notify_admins_of_signup() from public, anon, authenticated;

drop trigger if exists on_profile_created_notify on public.profiles;
create trigger on_profile_created_notify after insert on public.profiles
  for each row execute function public.notify_admins_of_signup();
