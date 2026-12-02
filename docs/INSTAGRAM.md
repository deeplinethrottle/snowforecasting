# Snow Report Stories (and Reels)

Every time the dashboard republishes (every 3 hours), the site also renders a
fresh **DeepLineThrottle Snow Report**:

| File | What it is |
| --- | --- |
| `reel.mp4` | ~35 s vertical Reel (1080×1920, 30 fps, H.264): intro, "Where's it snowing?" leaderboard, one slide per riding area, outro with "link in bio" and the avalanche.ca reminder |
| `story.png` | The daily Story: every area ranked with its confidence, one line on the area with the most snow, and **snow.deeplinethrottle.com** printed large ("free public view · sign up for more · link in bio") |
| `cover.jpg` | Cover frame for the Reel |
| `caption.txt` | The written snow report used as the caption on every post (copy-paste or auto-post): each area ranked with its total, models' range, the AI's call, best day, temperatures and per-spot totals, plus hashtags. Kept under Instagram's 2,200-character limit by dropping detail when needed |

They are served at **<https://snow.deeplinethrottle.com/social/>**,
a preview page with download buttons and a "Copy caption" button.

There are two ways to get them onto Instagram.

**Stories only by default.** Daily Reels would crowd the @deeplinethrottle
grid, so the auto-post publishes just the Story and sends people to the site.
The Reel and caption are still made every day for special posts by hand. To
change it, set `post` under `[instagram]` in `config/social.toml` to `"story"`,
`"reel"` or `"both"`.

Set the Instagram **bio link** to <https://snow.deeplinethrottle.com/>: the Story
says "link in bio", and Stories posted through the API can't carry a link
sticker.

## Option A: post by hand (no setup)

1. On your phone, open <https://snow.deeplinethrottle.com/social/>.
2. Tap **Download Story** (it lands in Photos/Gallery).
3. In Instagram, post it as a Story. When posting by hand you can also add a
   **link sticker** to <https://snow.deeplinethrottle.com/>.
4. Occasionally, for a big storm: tap **Download Reel** and **Copy caption**,
   and post the Reel with the caption (add a song from Instagram's library if
   you like).

## Option B: automatic posting (one-time setup, ~20 minutes)

The workflow **Post Snow Report to Instagram** (`.github/workflows/social.yml`)
posts the Story at **7:00 AM Alberta time** every day, using the official
Instagram API. It never posts twice on the same day (a successful post leaves a
marker for that date; run it by hand with **force** to post again) and skips if
the site has not published today's report yet.

Posts go to **@deeplinethrottle** (<https://www.instagram.com/deeplinethrottle/>),
not @turbo_todd. Because @deeplinethrottle is a second account added under the
@turbo_todd login, watch which account is active in each step below. As a
safety net the workflow checks the account behind the token and refuses to
post unless it is `deeplinethrottle` (set `instagram_username` in
`config/social.toml` to change that).

### 1. Make @deeplinethrottle a professional account

In the Instagram app, tap your profile picture and **switch to
@deeplinethrottle** first (hold the profile tab, or tap the username at the top
of your profile). Then go to **Settings → Account type and tools → Switch to
professional account** and pick **Creator** or **Business**. Both are free.
This only changes @deeplinethrottle; @turbo_todd stays as it is.

### 2. Create a Meta app

1. Go to <https://developers.facebook.com/apps> and log in (any Facebook
   account works; it is only the developer login).
2. **Create app** → use case **"Manage messaging & content on Instagram"**
   → name it e.g. *DeepLineThrottle Snow Report* → create.
3. In the app's left menu open **Instagram → API setup with Instagram login**.
4. Under **Generate access tokens**, click **Add account**. Instagram's login
   window opens: log in as **deeplinethrottle**. If it shows @turbo_todd
   already signed in, choose **Switch accounts** (or "Not you?") and pick
   @deeplinethrottle; doing this step in a private/incognito browser window
   avoids the mix-up. Approve the permissions
   (`instagram_business_basic`, `instagram_business_content_publish`).
5. Check the account listed is **deeplinethrottle**, then click
   **Generate token** next to it. Copy:
   - the **token** (long string starting with `IG...`), and
   - the **Instagram user ID** (the number shown next to the account).

The app can stay in **Development** mode: it only posts to your own account,
which is already added to the app by step 4. No App Review is needed for that.

### 3. Give them to GitHub

In <https://github.com/deeplinethrottle/snowforecasting/settings/secrets/actions>:

- **Secrets** tab → **New repository secret** → name `IG_ACCESS_TOKEN`, value: the token.
- **Variables** tab → **New repository variable** → name `IG_USER_ID`, value: the user ID.

### 4. Test without posting

**Actions → Post Snow Report to Instagram → Run workflow**, leave
**"Only check the setup"** ticked → **Run**. A green run that says
*"Dry run: Instagram credentials work for @deeplinethrottle; nothing posted."*
means you are set. If it names @turbo_todd instead, the token is for the wrong
account: redo step 2.4 signed in as deeplinethrottle.

To post today's Story right now, run it again with the box unticked (the **What to post** menu also offers `reel` or `both` for a one-off).

### 5. Turn on daily posting

**Variables** tab → **New repository variable** → `INSTAGRAM_AUTOPOST` = `true`.
Set it to `false` (or delete it) to pause.

### 6. Keep the token alive

Tokens from step 2 last **60 days**. Either:

- **Automatic:** create a fine-grained GitHub token at
  <https://github.com/settings/personal-access-tokens/new> with access to only
  `deeplinethrottle/snowforecasting` and the permission **Secrets: Read and
  write**. Save it as the repository secret `GH_SECRETS_TOKEN`. Every Monday
  the workflow then renews `IG_ACCESS_TOKEN` for another 60 days.
- **By hand:** every ~50 days repeat step 2.5 and replace `IG_ACCESS_TOKEN`.

If the account is connected to a Facebook Page and you prefer Facebook Login
(for example with a non-expiring Business Manager system-user token), set the
variable `IG_API_HOST` to `graph.facebook.com` and use that token and the
Instagram business account id instead. Everything else is the same.

## Changing the look and content

Edit `config/social.toml`:

- `areas`: which areas appear, in which order.
- `window_days`: the big number on each slide (default: next 3 days).
- `chart_days`: days in each slide's bar chart (default 5).
- `hashtags` (at most 5, Instagram's limit; extras are dropped), `safety` and `footer`: the caption.
- `audio`: path to a royalty-free track committed to the repo (for example
  `assets/audio/track.mp3`). Posts made through the API cannot use
  Instagram's own music library, so leave this empty if you add music by hand.

Logo: put the logo at `site/logo.png` (the dashboard uses the same file) and it
appears next to the wordmark in the Reel and Story.

The look follows DeepLineThrottle's *Respect The Send* titles: night-blue sled
footage, Barlow Condensed titles with one glowing orange word (#FE692A),
wide-tracked small caps, orange rules and navy cards with an orange edge.
Fonts are Barlow Condensed and Inter (SIL Open Font License) in `assets/fonts/`.
The background is a frame from the Respect The Send footage,
`assets/backgrounds/sled-night.jpg`; set `background` in `config/social.toml`
to use another photo.

Try it locally after a collection run:

```bash
pip install -r requirements-social.txt
python -m snowforecast.social render --out out/social      # reads data/exports
open out/social/index.html
```

## Avalanche ratings

Avalanche Canada danger ratings are **kept out** of the Reel, Story and caption
until Avalanche Canada agrees to their use in DeepLineThrottle posts. While
that is off, AI headlines that mention avalanche danger are replaced with a
plain snowfall headline. The general reminder "Check avalanche.ca before you
ride. Carry beacon, shovel and probe." is always shown.

Once permission is granted, set the repository variable
`SOCIAL_SHOW_AVALANCHE` = `true` (or `show_avalanche_ratings = true` in
`config/social.toml`). Each area slide then shows today's alpine, treeline and
below-treeline ratings in Avalanche Canada's colours.
