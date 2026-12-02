"""DeepLineThrottle Snow Report for Instagram.

    python -m snowforecast.social render [--exports data/exports] [--out out/social]
        Writes story.png, latest.json and a preview page index.html; with
        [instagram] post = "reel" or "both" (or --reel) also reel.mp4, cover.jpg
        and caption.txt. Needs no Instagram account.

    python -m snowforecast.social post --site https://snow.deeplinethrottle.com
        Publishes the Story (and/or Reel, see [instagram] post in
        config/social.toml) that the dashboard site is serving under /social/,
        if it is today's. Needs IG_USER_ID
        and IG_ACCESS_TOKEN (see docs/INSTAGRAM.md). --dry-run only checks.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from ..config import ROOT
from ..export import EXPORT_DIR
from ..timeutil import local_today
from .caption import build_caption, caption_marker
from .data import build_report, load_social_config
from .render import render_reel, render_story, reel_still

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate"><meta http-equiv="Pragma" content="no-cache"><meta http-equiv="Expires" content="0">
<title>Snow Report media</title>
<style>
:root{color-scheme:dark}body{margin:0;background:#0c0f14;color:#eef2f7;font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px}h1{font-size:26px;margin:0 0 4px}
p{color:#9aa6b5;margin:0 0 18px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px}
video,img{width:100%;border-radius:12px;background:#141a22;display:block}
textarea{width:100%;box-sizing:border-box;min-height:340px;background:#141a22;color:#eef2f7;border:1px solid #232a34;border-radius:12px;padding:12px;font:14px/1.45 system-ui,sans-serif}
a,button{display:inline-block;margin:10px 8px 0 0;padding:9px 14px;border-radius:999px;border:1px solid #d7261e;background:#d7261e;color:#fff;text-decoration:none;font:600 14px system-ui,sans-serif;cursor:pointer}
h2{font-size:17px;margin:0 0 8px}
</style></head><body><main>
<h1>DeepLineThrottle Snow Report · {date}</h1>
<p>Rendered {rendered_local} from forecast data of {data}. Post it as an Instagram Story (add a link sticker to snow.deeplinethrottle.com when posting by hand), or let the Instagram workflow post it at 7 AM.</p>
<div class="grid">
<section><h2>Today's Story</h2><img src="story.png?v={v}" alt="Story image"><a href="story.png?v={v}" download>Download Story</a></section>
{reel}</div></main></body></html>
"""

# Only when [instagram] post is "reel" or "both": the Reel and its caption.
REEL_SECTIONS = """<section><h2>Reel</h2><video src="reel.mp4?v={v}" controls playsinline poster="cover.jpg?v={v}"></video><a href="reel.mp4?v={v}" download>Download Reel</a></section>
<section><h2>Caption</h2><textarea id="c" readonly>{caption}</textarea><button onclick="navigator.clipboard.writeText(document.getElementById('c').value).then(()=>this.textContent='Copied')">Copy caption</button></section>
"""


def cmd_render(args) -> int:
    cfg = load_social_config()
    on = date.fromisoformat(args.date) if args.date else None
    report = build_report(args.exports, cfg, on)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    caption = build_caption(report)
    render_story(report, out / "story.png")
    # Stories only by default: the Reel is made only when [instagram] post asks for it.
    make_reel = (args.reel or cfg.instagram_post in ("reel", "both")) and not args.no_video
    for stale in ("reel.mp4", "cover.jpg", "caption.txt"):
        (out / stale).unlink(missing_ok=True)
    if make_reel:
        (out / "caption.txt").write_text(caption)
        reel_still(report, 1).save(out / "cover.jpg", quality=90)
        audio = ROOT / cfg.audio if cfg.audio else None
        render_reel(report, out / "reel.mp4", audio=audio)
    rendered = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    now_local = datetime.now(ZoneInfo(cfg.timezone))
    rendered_local = now_local.strftime("%a %b %-d, %-I:%M %p")
    manifest = {
        "date": report.date.isoformat(),
        "marker": caption_marker(report),
        "rendered_at": rendered,
        "data_generated_at": report.generated_at,
        "has_ai": report.has_ai,
        "avalanche_ratings": cfg.show_avalanche_ratings,
        "reel": "reel.mp4" if make_reel else None,
        "story": "story.png",
        "cover": "cover.jpg" if make_reel else None,
        "caption": caption,
        "areas": [{"id": a.id, "name": a.name, "window_cm": a.window_cm} for a in report.ranked],
    }
    (out / "latest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    (out / "index.html").write_text(PAGE.replace("{reel}", REEL_SECTIONS if make_reel else "").replace("{date}", html.escape(report.date_label))
                                    .replace("{rendered_local}", html.escape(rendered_local))
                                    .replace("{v}", rendered.replace(":", "").replace("-", ""))
                                    .replace("{data}", html.escape(str(report.generated_at)[:16]))
                                    .replace("{caption}", html.escape(caption)))
    print(f"Snow Report {report.date_label}: {', '.join(f'{a.name} {a.window_cm}' for a in report.ranked)}")
    print(f"Wrote {', '.join(sorted(p.name for p in out.iterdir()))} to {out}")
    return 0


def cmd_post(args) -> int:
    from .instagram import Instagram, InstagramError

    base = args.site.rstrip("/") + "/social/"
    manifest = requests.get(base + "latest.json", params={"t": int(datetime.now().timestamp())}, timeout=30)
    manifest.raise_for_status()
    m = manifest.json()
    cfg = load_social_config()
    today = local_today(cfg.timezone).isoformat()
    print(f"Site is serving the report for {m['date']} (rendered {m['rendered_at']}); today is {today}.")
    if m["date"] != today and not args.force:
        print("::warning title=Snow Report not posted::the site has not published today's report yet")
        return 1
    what = args.what or cfg.instagram_post
    post_reel, post_story = what in ("reel", "both"), what in ("story", "both")
    print(f"Posting: {what}")
    if post_reel and not m.get("reel"):
        print("::error::the site has no Reel video (set post = \"reel\" or \"both\" under [instagram] in config/social.toml)")
        return 1

    ig = Instagram.from_env()
    if ig is None:
        print("::notice title=Snow Report not posted::IG_USER_ID / IG_ACCESS_TOKEN are not set (see docs/INSTAGRAM.md)")
        return 0
    try:
        who = ig.username()
        want = cfg.instagram_username.lstrip("@").lower()
        if want and who.lower() != want:
            print(f"::error title=Wrong Instagram account::the token is for @{who}, not @{want}; nothing posted "
                  "(see docs/INSTAGRAM.md step 2)")
            return 1
        # Reels carry the caption, so a posted Reel is easy to spot. Stories have no
        # caption; the workflow keeps a once-a-day marker for them instead.
        if post_reel and ig.already_posted(m["marker"]) and not args.force:
            print(f"Already posted: {m['marker']}")
            return 0
        if args.dry_run:
            print(f"Dry run: Instagram credentials work for @{who}; nothing posted.")
            return 0
        stamp = m["rendered_at"].replace(":", "")
        if post_reel:
            rid = ig.post_reel(f"{base}{m['reel']}?v={stamp}", m["caption"], f"{base}{m['cover']}?v={stamp}")
            print(f"::notice title=Reel posted::{m['marker']} (media {rid})")
        if post_story:
            sid = ig.post_story(f"{base}{m['story']}?v={stamp}")
            print(f"::notice title=Story posted::{m['marker']} (media {sid})")
    except InstagramError as exc:
        print(f"::error title=Instagram::{exc}")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m snowforecast.social", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render", help="render the Reel, Story and caption")
    r.add_argument("--exports", default=str(EXPORT_DIR))
    r.add_argument("--out", default=str(ROOT / "out" / "social"))
    r.add_argument("--date", help="report date YYYY-MM-DD (default: today in the report time zone)")
    r.add_argument("--no-video", action="store_true", help="skip the Reel (faster)")
    r.add_argument("--reel", action="store_true", help="also make the Reel even when posting Stories only")
    r.set_defaults(func=cmd_render)
    q = sub.add_parser("post", help="publish the site's current Reel and Story to Instagram")
    q.add_argument("--site", required=True, help="dashboard base URL")
    q.add_argument("--dry-run", action="store_true")
    q.add_argument("--force", action="store_true", help="post even if not today's or already posted")
    q.add_argument("--what", choices=["story", "reel", "both"],
                   help="what to post (default: [instagram] post in config/social.toml)")
    q.set_defaults(func=cmd_post)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
