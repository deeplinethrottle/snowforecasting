# DeepLineThrottle Snow Forecast

Collects snowfall forecasts and observations for popular snowmobile areas in
BC, Alberta and Hyder, Alaska, blends them into one number per area per day,
and publishes JSON for the dashboard and the Reels/Stories generator.

Areas: Revelstoke (Boulder Mountain, Frisby Ridge, Joss Mountain), Golden (Quartz Creek, Silent Pass, Gorman Lake), Valemount (Clemina Creek, Allan Creek), Blue River, McBride, Sicamous, Whistler, Hyder.
Each one is forecast at a riding point and elevation (see `config/areas.toml`),
not at the town.

## How it works

```
 Open-Meteo (7 models) ─┐
 NWS grid (Hyder)       ├─► daily_values ──► area_daily (blend) ──► exports/*.json
 BC snow pillows        │   (SQLite, one         │
 ECCC precip analysis   │    row per area,       └─ quick picks: Yesterday, Today,
 Avalanche Canada       │
 ECMWF seasonal + ERA5  ┘    date, source,          Tomorrow, This/Next Week,
                             model, variable)       This/Next Month
```

- **Future days**: weighted blend of the models still in range (HRDPS weighted
  highest for 48 h, then RDPS, ECMWF, and the rest). The spread between models
  becomes a high / medium / low confidence label and a low–high range.
- **Past days**: observed where possible: snow pillow depth change first, then
  ECCC's precipitation analysis converted at 10:1 when it was below freezing at
  riding elevation, then model estimates.
- **Beyond ~16 days** (rest of This Month, Next Month): no centimetre totals;
  the export marks how many days are covered and attaches monthly outlooks:
  probability of above / near / below normal precipitation and temperature,
  from the ECMWF seasonal ensemble compared with 30 years of ERA5 at the same point.
- Every forecast is kept by the date it was issued, so later we can score which
  model is most accurate for each area and weight it accordingly.

## AI outlooks

`snowforecast/ai_outlook.py` runs after the collector. For each area it builds a
brief (each model's snowfall for 10 days, spread between models, freezing level
vs riding elevation, wind, observed snow, avalanche danger, monthly outlook) and
asks Claude for a structured, plain-language outlook. Output goes to
`data/exports/ai/`. Setup and cost: [docs/SETUP.md](docs/SETUP.md#5-ai-outlooks-claude-api-key).

## Run it

```bash
pip install -r requirements.txt
python -m snowforecast run          # collect + blend + export + status
python -m snowforecast collect --only open-meteo nws
python -m snowforecast status       # last result per source and area
pytest -q
```

Data goes to `data/snow.db` and `data/exports/`. In production GitHub Actions
runs it every 3 hours and publishes to the `data` branch
(`.github/workflows/collect.yml`).

## Dashboard

`site/index.html` is a single static page that reads `data/summary.json` and
`data/areas/<id>.json`. It is published to GitHub Pages after every collection
run: https://snow.deeplinethrottle.com/ (setup in
[docs/SETUP.md](docs/SETUP.md#4-the-dashboard-github-pages)).

To try it locally after a run: `cp -r data/exports site/data && python -m http.server -d site`.

## Snow Report Stories

After every dashboard publish, `python -m snowforecast.social render` draws a
branded Instagram Story (`story.png`) from the same exports, and the site
serves it at https://snow.deeplinethrottle.com/social/ . The workflow
`.github/workflows/social.yml` can post it to Instagram every morning. A Reel
and caption can be switched back on in `config/social.toml`.
Setup and options: [docs/INSTAGRAM.md](docs/INSTAGRAM.md).

Accounts, keys and permissions: [docs/SETUP.md](docs/SETUP.md).

Free teaser and members sign-in (Supabase), admin page and privacy notice: [docs/MEMBERS.md](docs/MEMBERS.md).

## Tables

| Table | One row per |
|---|---|
| `daily_values` | area, date, source, model, variable, issue date |
| `area_daily` | area, date: blended snow, range, confidence, temps, wind, freezing level, snow depth, avalanche ratings |
| `avalanche` | area, date: alpine / treeline / below-treeline danger |
| `outlooks` | area, period: above / near / below normal |
| `stations` | snow pillow chosen for each area |
| `runs` | every fetch, ok or error, for monitoring |
