-- Rider feedback: the "Feedback" button on the site saves a short message here,
-- emails every admin, and admins read the messages on admin.html.
--
-- One-time setup, in Supabase: SQL Editor → New query → paste this whole file
-- → Run. Safe to run again. The email alert reuses the Resend key and pg_net
-- you set up for sign-up alerts (supabase/signup_alert.sql); without them the
-- feedback is still saved, just with no email.
--
-- Spam protection (all checked here in the database, not just in the browser):
--   * a hidden "website" field that people never see; bots that fill it are dropped
--   * the form must have been open at least 3 seconds
--   * 3 to 2000 characters, at most 3 links
--   * at most 3 messages an hour from one signed-in account or one email address
--   * at most 30 messages an hour from everyone together (so alerts can't flood your inbox)
-- No IP addresses are stored.

create table if not exists public.feedback (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  kind        text not null default 'other'
              check (kind in ('idea', 'problem', 'forecast', 'other')),
  message     text not null check (char_length(message) between 3 and 2000),
  contact     text check (contact is null or char_length(contact) <= 200),
  page        text check (page is null or char_length(page) <= 300),
  user_id     uuid references auth.users (id) on delete cascade,   -- deleting an account deletes its feedback
  status      text not null default 'new' check (status in ('new', 'done'))
);
create index if not exists feedback_created_at on public.feedback (created_at desc);

alter table public.feedback enable row level security;
revoke insert, update, delete on public.feedback from anon, authenticated;
revoke select on public.feedback from anon;
grant select on public.feedback to authenticated;           -- row level security: admins only

drop policy if exists "admins read feedback" on public.feedback;
create policy "admins read feedback" on public.feedback
  for select to authenticated using (public.is_admin());

-- ---------- Sending feedback (anyone, signed in or not) ----------
create or replace function public.submit_feedback(
  message text, kind text default 'other', contact text default null,
  page text default null, website text default null, elapsed_ms integer default 0)
returns void language plpgsql security definer set search_path = '' as $$
declare
  uid   uuid := auth.uid();
  msg   text := btrim(coalesce(message, ''));
  who   text := nullif(lower(btrim(coalesce(contact, ''))), '');
begin
  -- Bots: the hidden field is filled in, or the form was sent too fast. Pretend it worked.
  if coalesce(website, '') <> '' or coalesce(elapsed_ms, 0) < 3000 then return; end if;

  if char_length(msg) < 3 then raise exception 'Please write a little more.'; end if;
  if char_length(msg) > 2000 then raise exception 'Please keep it under 2000 characters.'; end if;
  if (select count(*) from regexp_matches(msg, 'https?://|www\.', 'gi')) > 3 then
    raise exception 'Please include no more than 3 links.';
  end if;
  if who is not null and who !~ '^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$' then
    raise exception 'That email address doesn''t look right.';
  end if;
  if uid is not null and who is null then
    select nullif(email, '') into who from public.profiles where id = uid;
  end if;

  if (select count(*) from public.feedback f where f.created_at > now() - interval '1 hour') >= 30
     or (uid is not null and (select count(*) from public.feedback f
                              where f.user_id = uid and f.created_at > now() - interval '1 hour') >= 3)
     or (who is not null and (select count(*) from public.feedback f
                              where f.contact = who and f.created_at > now() - interval '1 hour') >= 3) then
    raise exception 'Thanks! We''ve had a lot of feedback just now. Please try again in an hour.';
  end if;

  insert into public.feedback (kind, message, contact, page, user_id)
  values (case when kind in ('idea', 'problem', 'forecast') then kind else 'other' end,
          msg, who, left(nullif(btrim(coalesce(page, '')), ''), 300), uid);
end $$;

-- ---------- Admin actions ----------
create or replace function public.admin_set_feedback_status(target bigint, new_status text)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if new_status not in ('new', 'done') then raise exception 'unknown status %', new_status; end if;
  update public.feedback set status = new_status where id = target;
end $$;

create or replace function public.admin_delete_feedback(target bigint)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  delete from public.feedback where id = target;
end $$;

-- ---------- Email every admin about new feedback (through Resend) ----------
create or replace function public.notify_admins_of_feedback()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  api_key text;
  admins  text[];
  label   text := case new.kind when 'idea' then 'Idea' when 'problem' then 'Problem'
                                when 'forecast' then 'Forecast was off' else 'Feedback' end;
  safe    text := replace(replace(replace(new.message, '&', '&amp;'), '<', '&lt;'), '>', '&gt;');
  who     text := coalesce(replace(replace(replace(new.contact, '&', '&amp;'), '<', '&lt;'), '>', '&gt;'), 'no email given');
begin
  select decrypted_secret into api_key from vault.decrypted_secrets where name = 'resend_api_key' limit 1;
  select array_agg(email) into admins from public.profiles where role = 'admin' and email <> '';
  if api_key is null or admins is null then
    return new;                        -- email alerts not set up: the feedback is still saved
  end if;
  perform net.http_post(
    url     := 'https://api.resend.com/emails',
    headers := jsonb_build_object('Authorization', 'Bearer ' || api_key, 'Content-Type', 'application/json'),
    body    := jsonb_strip_nulls(jsonb_build_object(
      'from',     'DeepLineThrottle Snow <no-reply@deeplinethrottle.com>',
      'to',       to_jsonb(admins),
      'reply_to', new.contact,                  -- so you can just hit Reply
      'subject',  label || ': ' || left(regexp_replace(new.message, '\s+', ' ', 'g'), 60),
      'html',     '<p><b>' || label || '</b> from ' || who || '</p>'
                  || '<blockquote style="white-space:pre-wrap;border-left:3px solid #fe692a;margin:0;padding:4px 12px">' || safe || '</blockquote>'
                  || '<p><a href="https://snow.deeplinethrottle.com/admin.html#feedback">See all feedback</a></p>'
                  || '<p style="color:#888;font-size:12px">You get this because you are an admin of snow.deeplinethrottle.com.</p>',
      'text',     label || ' from ' || coalesce(new.contact, 'no email given') || E':\n\n' || new.message
                  || E'\n\nAll feedback: https://snow.deeplinethrottle.com/admin.html#feedback'
    ))
  );
  return new;
exception when others then
  raise warning 'feedback alert email failed: %', sqlerrm;
  return new;
end $$;

drop trigger if exists on_feedback_notify on public.feedback;
create trigger on_feedback_notify after insert on public.feedback
  for each row execute function public.notify_admins_of_feedback();

-- ---------- Who may call what ----------
revoke execute on function public.notify_admins_of_feedback() from public, anon, authenticated;
revoke execute on function public.submit_feedback(text, text, text, text, text, integer),
  public.admin_set_feedback_status(bigint, text), public.admin_delete_feedback(bigint) from public;
grant usage on schema public to anon, authenticated;
grant execute on function public.submit_feedback(text, text, text, text, text, integer) to anon, authenticated;
grant execute on function public.admin_set_feedback_status(bigint, text), public.admin_delete_feedback(bigint) to authenticated;
