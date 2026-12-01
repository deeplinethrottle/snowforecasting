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

The address is `https://deeplinethrottle.github.io/snowforecasting/`.
To use your own domain (for example `snow.deeplinethrottle.com`), add it under
**Settings → Pages → Custom domain** and create the CNAME record it shows.

To add your logo, put a `logo.png` (transparent, roughly 3:1) in `site/`.
