# Members area: free teaser + sign-in for the detailed forecasts

snow.deeplinethrottle.com has two levels:

| Free, no sign-in | Members (signed in and approved) |
|---|---|
| Snowfall ranking for every area for Yesterday, Today and Tomorrow (best estimate) | Riding spots (Boulder, Frisby, Joss, Silent Pass, Quartz, Gorman, Clemina, Allan Creek, …) |
| Map with area pins | This Week, Next Week, This Month, Next Month and custom dates |
| Avalanche danger ratings (safety info stays free) | Low-to-high model ranges and confidence |
| | Day-by-day chart and table (wind, gusts, freezing level, temperatures, snow depth) |
| | Full AI outlook (headline, best days, next storm, model agreement, spot by spot) and monthly outlooks |

The split is set in `snowforecast/members.py` (`FREE_PICKS`, `teaser_*`).

**Why Supabase:** this repository and the Pages site are public, so anything on
the `data` branch or served by Pages can be downloaded by anyone. Once the
members area is on, the detailed forecasts and the database live in private
Supabase storage that only approved members can read (enforced by Supabase,
not by the web page), and only the teaser is published publicly.

**Until you finish these steps nothing changes:** the site stays fully open.

Everything below is on Supabase's free plan. Time needed: about 30 minutes,
most of it the email setup in step 4.

---

## 1. Create the Supabase project

1. Go to https://supabase.com and click **Start your project**. Signing up with GitHub is quickest.
2. **New project**:
   - Name: `deeplinethrottle-snow`
   - Database password: click **Generate**, and save it in your password manager (you rarely need it)
   - Region: **Canada (Central)**. This keeps member emails in Canada, as the privacy notice says.
   - Plan: Free
3. Wait a minute or two for it to finish setting up.

The free plan pauses a project after a week with no activity. The forecast
collector touches it every 3 hours, so this won't happen.

## 2. Create the tables, rules and storage

1. In the Supabase project, open **SQL Editor** (left sidebar) → **New query**.
2. Open [`supabase/schema.sql`](../supabase/schema.sql) in this repository, copy all of it, paste it in, and click **Run**.
   It should say "Success. No rows returned".

## 3. Sign-in settings

1. **Authentication → URL Configuration**
   - Site URL: `https://snow.deeplinethrottle.com`
   - Redirect URLs → **Add URL**: `https://snow.deeplinethrottle.com/**`
2. **Authentication → Sign In / Providers → Email**: leave it enabled (it is by default).
3. Optional, recommended for phones: **Authentication → Emails → Templates → Magic Link**. Under the link, add the line
   `Or type this code: {{ .Token }}`
   so people whose email app opens links in a different browser can type the code on the sign-in page instead.

## 4. Email sending (needed before real members sign up)

Supabase's built-in email only sends to your own team's addresses, and only a
few per hour. Anyone else needs a real email sender. Resend is free for up to
3,000 emails a month:

1. Sign up at https://resend.com → **Domains → Add domain** → `deeplinethrottle.com`.
2. Resend shows a few DNS records (TXT and MX on a `send` subdomain, plus a DKIM TXT). Add each one in
   **GoDaddy → My Products → deeplinethrottle.com → DNS → Add New Record**. They don't touch your existing website or email.
   Click **Verify** in Resend once they're in (can take up to an hour).
3. Resend → **API Keys → Create API key** (permission: Sending access). Copy it.
4. Supabase → **Authentication → Emails → SMTP Settings → Enable custom SMTP**:
   - Sender email: `no-reply@deeplinethrottle.com`, sender name: `DeepLineThrottle Snow`
   - Host `smtp.resend.com`, port `465`, username `resend`, password = the Resend API key
5. Supabase → **Authentication → Rate Limits**: set "emails sent per hour" to something like 100.

You can do steps 5 to 7 first and test with your own email, since Supabase's built-in sender reaches you as the project owner.

## 5. Copy the keys into GitHub

In Supabase: **Project Settings → API Keys** (and **Project Settings → Data API** for the URL).
Newer projects show a *publishable* key and a *secret* key; older ones show *anon* and *service_role*. Either kind works.

In GitHub: **Settings → Secrets and variables → Actions**.

| Where in GitHub | Name | Value |
|---|---|---|
| **Variables** tab | `SUPABASE_URL` | your Project URL, copied from Supabase (`https://` + your project's own ID + `.supabase.co`) |
| **Variables** tab | `SUPABASE_ANON_KEY` | the publishable (or anon) key. It is meant to be public. |
| **Variables** tab | `CONTACT_EMAIL` | optional: the privacy contact shown on the privacy page |
| **Secrets** tab | `SUPABASE_SERVICE_ROLE_KEY` | the secret (or service_role) key. **Never put this one anywhere else.** |

## 6. Switch it on

Open https://github.com/deeplinethrottle/snowforecasting/actions/workflows/collect.yml in a desktop browser
(the GitHub phone app and narrow mobile pages hide the button). On the right, above the list of runs, click
**Run workflow**, keep "Branch: main", and click the green **Run workflow** button. Or just wait: it runs by
itself every 3 hours. That run:

- copies the forecast database into private Supabase storage (the first time, from the `data` branch),
- uploads the detailed forecasts for members,
- replaces the public `data` branch with the teaser only.

"Publish dashboard" then runs by itself and the site shows the free teaser with a **Sign in** button.

## 7. Make yourself the admin

1. Open https://snow.deeplinethrottle.com/account.html, enter your email and click the link you receive.
2. Back in Supabase → **SQL Editor** → New query, run (with your email):
   ```sql
   update public.profiles set role = 'admin' where email = 'you@example.com';
   ```
3. Reload the account page: you'll see **Manage members**, which is https://snow.deeplinethrottle.com/admin.html.

On the admin page you can approve people waiting for access, block or delete
them, make someone else an admin, keep a private note per person, and turn on
automatic approval if you stop wanting to approve each sign-up.


### Email me when someone signs up (optional)

Every admin gets an email from no-reply@deeplinethrottle.com when someone
creates an account, with a link to the admin page. One-time setup in Supabase:

1. **Database → Extensions**: search for `pg_net` and turn it on.
2. **Resend → API Keys → Create API key** (Sending access) and copy it.
3. **SQL Editor**, run (with your key):
   ```sql
   select vault.create_secret('re_YOUR_KEY', 'resend_api_key');
   ```
4. **SQL Editor**: paste all of [`supabase/signup_alert.sql`](../supabase/signup_alert.sql) and Run.

To test it, sign up with another email address. If an email doesn't arrive,
check **Emails** in Resend. To stop the alerts, run
`drop trigger on_profile_created_notify on public.profiles;`.

### Email riders when you approve them (optional)

When you click **Approve** on the admin page, the rider gets a "You're in!"
email with a button to the full forecast. Each person gets it at most once (not for automatic approvals). It uses the same Resend key and `pg_net` as the sign-up alert.

1. **SQL Editor** → **New query**.
2. Paste all of [`supabase/approval_email.sql`](../supabase/approval_email.sql) and click **Run**.

**Members you approved before this existed:** run this once in the SQL Editor:
```sql
select public.send_welcome_to_existing_members();
```
It emails every approved member who hasn't had the email yet (not admins, so
not you) and tells you how many it sent. Nobody gets it twice.

**To change the wording:** open that file, edit the lines in the `EDIT ME`
block (subject, heading, message, button text, sign-off), then paste the whole
file into the SQL Editor again and Run. Keep the single quotes around each
piece of text, and type an apostrophe twice inside it (`you''re`). To stop
these emails, run `drop trigger on_profile_approved_email on public.profiles;`.

The sign-in link emails themselves are Supabase's: edit them in
**Authentication → Emails → Templates**.

### Feedback form

The **Feedback** button (top of the dashboard, and in the footer and page
menus) opens a short form. Anyone can send feedback, signed in or not. Each
message is saved in Supabase, emailed to every admin (Reply goes straight to
the rider when they left an email), and listed under **Feedback** on the
admin page, where you can mark it done or delete it.

One-time setup in Supabase:

1. Open **SQL Editor** → **New query**.
2. Paste all of [`supabase/feedback.sql`](../supabase/feedback.sql) and click **Run**. It's safe to run again.

That's it. The email alert uses the same Resend key and `pg_net` as the
sign-up alert above; without them, feedback is still saved, just not emailed.

Spam protection is built into the database: a hidden field bots fill in, a
minimum of 3 seconds on the form, a 2000-character and 3-link limit, at most
3 messages an hour per person and 30 an hour overall. No IP addresses are
stored. To stop the emails but keep the form, run
`drop trigger on_feedback_notify on public.feedback;`.

---

## Privacy (Canada)

Storing member emails makes this a personal-information system under PIPEDA
(and Alberta's PIPA). What's in place:

- A privacy notice at `/privacy.html`, linked from the sign-in form and the footer. Read it and adjust anything that isn't accurate.
  It's a sensible starting point, not legal advice.
- Data stays in Supabase's Canada (Central) region.
- We store only what's needed: email, join/last-visit dates, membership status and plan.
- Members can delete their own account at any time from the account page (it erases them from the database).
- **Email marketing (CASL):** members get no newsletters unless they tick the opt-in box on their account page.
  The date they agreed is stored. The admin page shows who agreed (✉). Every marketing email must include an unsubscribe link.
- Set the `CONTACT_EMAIL` variable so the notice has a real contact.
- GoatCounter visit counts stay cookie-free and anonymous.

## Paid plans later (Stripe)

Nothing is charged today. The groundwork:

- Each profile has `plan` (`free` now), `access_until` and `stripe_customer_id`.
- Who can read the detailed forecasts is decided in one database function, `public.has_member_access()` in `supabase/schema.sql`.

When you're ready, the usual setup is a Stripe Payment Link or Checkout page plus
a small Supabase Edge Function that receives Stripe's webhook and sets `plan`
and `access_until`. Then change `has_member_access()` to, for example,
`role = 'member' and plan = 'pro' and access_until > now()` and turn on automatic approval.
Free accounts would keep the teaser. Before charging, also buy the Open-Meteo commercial
API plan (see [SETUP.md](SETUP.md)); the free tier is non-commercial only.

## How it fits together

- `supabase/schema.sql` creates the profiles table, the admin functions and the private buckets `members` (detailed forecasts; members can read) and `backend` (the database; the collector only).
- `snowforecast/members.py` (run by **Collect forecasts**): `restore-db`, `publish` (uploads + writes the teaser), `fetch-exports` (downloads the full set, e.g. for rendering Reels), `teaser` (offline).
- `site/config.js` is written by **Publish dashboard** from the variables above; `site/auth.js` handles sign-in and loads member data; `account.html`, `admin.html` and `privacy.html` are the new pages.
- If the Supabase upload fails, the run stops before publishing, so the detailed data never falls back to being public.
- Turning it off: delete the `SUPABASE_SERVICE_ROLE_KEY` secret and the `SUPABASE_*` variables. The next run publishes everything publicly again but starts a fresh database, so first download `backend/snow.db` from Supabase Storage if you want to keep the history.

Known limits: GitHub Actions run artifacts from the CI workflow (a throwaway test
collection, kept 7 days) and anything someone already downloaded from the
public `data` branch before the switch stay visible. New forecasts don't.
