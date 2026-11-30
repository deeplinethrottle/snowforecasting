"""Turn a run log and summary.json into GitHub notice annotations (readable via the checks API)."""

import json
import sys


def notice(title: str, body: str) -> None:
    body = body[:3500].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::notice title={title}::{body}")


log = open(sys.argv[1]).read()
notice("run log", log[-3500:])
try:
    summary = json.load(open(sys.argv[2]))
    lines = []
    for a in summary["areas"]:
        picks = {k: (v["snow_cm"], v["days_with_data"], v["days"]) for k, v in a["quick_picks"].items()}
        avy = a["avalanche"][0] if a["avalanche"] else {}
        lines.append(f"{a['id']}: {json.dumps(picks)} avy={avy.get('alpine')}/{avy.get('treeline')}/{avy.get('below_treeline')} st={[s['station_id'] for s in a['stations']]}")
    notice("summary", "\n".join(lines))
    first = summary["areas"][0]
    notice("outlooks", "\n".join(f"{a['id']}: " + json.dumps(a["outlooks"]) for a in summary["areas"][:3]))
    notice("today sample", json.dumps(first["today_conditions"]))
except Exception as exc:
    notice("summary failed", repr(exc))
