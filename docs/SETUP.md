# Setup: accounts, keys and permissions

The collector runs on GitHub Actions in this repository. Nothing has to be
hosted elsewhere. Most sources are open data and need no account.

| Source | What it gives us | Account or key | Action for you |
|---|---|---|---|
| Open-Meteo | 7 weather models: HRDPS, RDPS, GDPS, ECMWF, GFS, ICON, UK Met Office (16 days), plus ECMWF seasonal and ERA5 history for monthly outlooks | Free tier is **non-commercial only** | Buy an API subscription before public/commercial use, then add it as the `OPEN_METEO_API_KEY` repository secret |
| ECCC MSC GeoMet (RDPA) | Observed 24 h precipitation for "Yesterday" | None (Open Government Licence – Canada) | Credit "Contains information from Environment and Climate Change Canada" |
| BC snow pillows | Observed snow depth and SWE near each area | None (Open Government Licence – BC) | Credit "Province of British Columbia" |
| US National Weather Service | Gridded forecast for Hyder | None | Optional: set a `SNOW_USER_AGENT` repository variable with a contact email |
| Avalanche Canada | Danger ratings per area | None for the API | **Ask Avalanche Canada for written permission** before putting ratings in branded Reels/Stories. Link back to avalanche.ca whenever ratings are shown |

## 1. Open-Meteo API key (needed before going public)

1. Choose a plan at https://open-meteo.com/en/pricing (the "Standard" API plan covers this volume: about 7 areas × 8 runs a day).
2. In GitHub: **Settings → Secrets and variables → Actions → New repository secret**.
   Name `OPEN_METEO_API_KEY`, value = your key.
3. Nothing else changes. The collector switches to the paid endpoint automatically when the secret exists.

Until then the collector uses the free endpoint, which is fine for building and testing.

## 2. Turn on the schedule

GitHub only runs scheduled workflows from the default branch, so collection
starts once this PR is merged. To run it straight away, open **Actions → Collect
forecasts → Run workflow**.

Each run replaces the `data` branch with one commit holding:

- `snow.db` – the SQLite database (all history; forecasts are kept per issue
  date so model accuracy can be scored later)
- `exports/summary.json` – every area with Yesterday … Next Month totals
- `exports/areas/<area>.json` – daily rows for one area

GitHub Actions minutes: about 1–2 minutes per run, roughly 400 minutes a month,
inside the free allowance for private repositories (2,000 minutes).

## 3. Moving riding points

Edit `config/areas.toml`. Each area has a `lat`, `lon` and `elevation_m` for
the place people ride. To force a specific snow pillow, add
`pillow_station = "2A06P"` (station code) to that area.

## 4. The dashboard (GitHub Pages)

The dashboard lives in `site/`. The **Publish dashboard** workflow
(`.github/workflows/pages.yml`) copies it together with the latest
`exports/` from the `data` branch and publishes it after every collection run,
so it refreshes every 3 hours on its own.

One-time setup:

1. GitHub Pages is free for **public** repositories. For a private repository
   it needs GitHub Pro or a paid organization plan.
2. In GitHub: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. Open **Actions → Publish dashboard → Run workflow** (or wait for the next collection).

The address is **`https://snow.deeplinethrottle.com/`**. The old address
`https://deeplinethrottle.github.io/snowforecasting/` redirects there automatically.

### Custom domain (snow.deeplinethrottle.com)

The main site `deeplinethrottle.com` stays on GoDaddy; only the `snow`
subdomain points at GitHub Pages.

1. **GoDaddy DNS** (godaddy.com → My Products → `deeplinethrottle.com` → **DNS** →
   **Add New Record**): Type `CNAME`, Name `snow`, Value `deeplinethrottle.github.io`
   (no `/snowforecasting`, no `https://`), TTL 1 hour. Save. Don't change any other record.
2. **GitHub** (this repo → **Settings → Pages → Custom domain**): enter
   `snow.deeplinethrottle.com`, **Save**, and wait for "DNS check successful".
   Because the dashboard is published by GitHub Actions, this setting is the
   only place the domain lives (a `CNAME` file in the repo would be ignored).
3. When GitHub has issued the certificate (usually 15 minutes to an hour),
   tick **Enforce HTTPS** on the same page.
4. Optional but recommended: **your GitHub profile → Settings → Pages → Add a domain**,
   enter `deeplinethrottle.com`, and add the `TXT` record it shows in GoDaddy. This
   verifies the domain so nobody else can ever point a GitHub site at
   `*.deeplinethrottle.com`.

To add your logo, put a `logo.png` (transparent, roughly 3:1) in `site/`.

## 5. AI outlooks (Claude API key)

After each collection run, Claude reads every model's numbers for each riding
area, weighs where they agree, and writes a short sled-focused outlook:
headline, 2–4 sentence outlook, next storm with a cm range, best riding days,
model agreement (and which models are outliers), concerns (rain line, wind,
avalanche) and a social caption for Reels/Stories.

1. Sign in at https://platform.claude.com, add a payment method under
   **Billing**, and create a key under **API keys** (name it e.g. `snowforecast-github`).
2. In GitHub: **Settings → Secrets and variables → Actions → New repository secret**.
   Name `ANTHROPIC_API_KEY`, value = the key.
3. Optional repository **variables** (same page, *Variables* tab):
   - `AI_MIN_HOURS` – minimum hours between rewrites of one area (default `6`).
     An area is also rewritten when its local day rolls over. Unchanged data is never re-sent.
   - `AI_MODEL` – default `claude-opus-5-5`.
   - `AI_EFFORT` – `low`, `medium` (default) or `high`.

Without the secret the step simply skips itself and the rest of the pipeline runs as before.

Cost: about 5,000 input and 1,000–3,000 output tokens per area per rewrite,
roughly 5–7 US cents each. With the defaults that is at most about 4 rewrites per area a
day, so around US$1–2 a day, often less. Each run log prints the tokens used.
Setting `AI_MIN_HOURS` to `12` roughly halves it. A monthly spend limit can be
set in the Claude Console under **Limits**.

Output (on the `data` branch):

- `exports/ai/summary.json` – every area's latest outlook
- `exports/ai/<area>.json` – one area's outlook
- table `ai_outlooks` in `snow.db` – every outlook ever written, for review

To see exactly what Claude is given for an area: `python -m snowforecast.ai_outlook --brief revelstoke`.

To rewrite every outlook straight away (for example after changing the prompt),
open **Actions → Collect forecasts → Run workflow** and tick
*Rewrite every AI outlook now*.

Each area's avalanche pointer comes from `avalanche_advice` in
`config/areas.toml` (default: Avalanche Canada). Hyder has its own wording
because no official avalanche forecast covers it.

Areas with riding spots (for example Revelstoke: Boulder, Frisby, Joss) get one
outlook that compares the spots; each spot's page shows that outlook with its
own line highlighted. Spots do not cost extra API calls.

## 6. Visitor stats (GoatCounter)

The dashboard sends anonymous page views to [GoatCounter](https://www.goatcounter.com),
a free, open-source analytics service. It sets no cookies and does not store IP
addresses; it uses the IP only for a moment to look up the visitor's country and
province/state. That keeps us clear of Canadian privacy rules (PIPEDA) without
a cookie banner.

One-time setup (about 3 minutes):

1. Go to <https://www.goatcounter.com/signup>.
2. For **Code** enter `deeplinethrottle`. It must be exactly this, because the
   dashboard sends its counts to `https://deeplinethrottle.goatcounter.com`.
   (If that code is taken, pick another and change the `data-goatcounter` URL
   near the top of `site/index.html` to match.)
3. For **Site domain** enter `snow.deeplinethrottle.com`.
4. Enter your email and a password, then confirm the email GoatCounter sends.

Counting starts on the next visit. Sign in at
<https://deeplinethrottle.goatcounter.com> to see:

- **Pages**: visits per day for the dashboard.
- **Events** (paths starting `area/`, `spot/`, `when/`): which riding areas,
  riding spots and date picks people tap, for example `spot/revelstoke_frisby`.
- **Locations**: visitors by country; click a country for provinces/states.
- **Referrers**, **Browsers**, **Systems**, **Sizes**: where visitors came from
  (Instagram, Facebook, Google…) and phone vs desktop.

Visits from `localhost` are not counted. To skip your own visits, open
`https://deeplinethrottle.goatcounter.com/ignore` once on each of your devices.

## 7. Members area (free teaser + sign-in)

See [MEMBERS.md](MEMBERS.md): Supabase account, keys, email sending, admin page and privacy notes.

## 8. Instagram Snow Reports

Reels, Stories and automatic posting: see [INSTAGRAM.md](INSTAGRAM.md).
