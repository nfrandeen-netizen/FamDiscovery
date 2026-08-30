"""Bake the demo into one self-contained HTML page.

The published demo has to run with no server behind it, so this generates the
offline dataset for every spot, embeds it, and swaps `fetch` for a shim that
answers the same routes out of that data. The page therefore runs the real
`app.js` and the real stylesheet, unmodified — the demo is the app, not a
mock-up of it, and it cannot drift from the app it is demonstrating.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["CRABCAST_DEMO"] = "1"

from app.conditions import PACIFIC, get_spot_conditions, rank_spots  # noqa: E402
from app.spots import BUOYS, TIDE_STATIONS, spots_north_to_south  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
WEB = PROJECT / "web"
DAYS = 3
OUT = PROJECT.parent / "demo" / "crabcast-demo.html"

# The hourly outlook is the bulk of the payload, and the chart only reads four
# fields per hour. Carrying the full factor breakdown for every hour of every
# spot would multiply the page size for data nothing renders.
HOURLY_KEEP = ("time", "score", "verdict", "safety")


def slim(payload: dict) -> dict:
    payload["hourly"] = [
        {
            "time": hour["time"],
            "score": hour["score"],
            "verdict": hour["verdict"],
            "safety": {"level": hour["safety"]["level"]},
        }
        for hour in payload.get("hourly", [])
    ]
    return payload


async def build_data() -> dict:
    spots = list(spots_north_to_south())

    conditions = {}
    for spot in spots:
        conditions[spot.id] = slim(await get_spot_conditions(spot, days=DAYS))

    ranked = await rank_spots(spots, days=2)

    return {
        "generated_at": datetime.now(PACIFIC).isoformat(),
        "spots": {
            "count": len(spots),
            "spots": [s.to_dict() for s in spots],
            "buoys": BUOYS,
            "tide_stations": TIDE_STATIONS,
        },
        "conditions": conditions,
        "leaderboard": {
            "generated_at": datetime.now(PACIFIC).isoformat(),
            "demo": True,
            "count": len(ranked),
            "results": ranked,
        },
    }


def body_markup() -> str:
    """The markup from index.html, minus the document scaffolding."""
    html = (WEB / "index.html").read_text()
    body = re.search(r"<body>(.*)</body>", html, re.S).group(1)
    # The real page loads app.js over HTTP; here it is inlined at the end.
    body = body.replace('<script src="/static/app.js"></script>', "")
    return body.strip()


FETCH_SHIM = """
/* Serve the same routes app.js already calls, out of the embedded snapshot.
   Anything else falls through to the network untouched. */
(function () {
  var data = window.__CRABCAST_DEMO__;

  function respond(payload) {
    return Promise.resolve({
      ok: true,
      status: 200,
      json: function () { return Promise.resolve(payload); },
      text: function () { return Promise.resolve(JSON.stringify(payload)); },
    });
  }

  function missing(detail) {
    return Promise.resolve({
      ok: false,
      status: 404,
      json: function () { return Promise.resolve({ detail: detail }); },
    });
  }

  var realFetch = window.fetch ? window.fetch.bind(window) : null;

  window.fetch = function (input) {
    var url = String(typeof input === 'string' ? input : (input && input.url) || '');

    if (url.indexOf('/api/spots') === 0) return respond(data.spots);
    if (url.indexOf('/api/leaderboard') === 0) return respond(data.leaderboard);

    if (url.indexOf('/api/conditions/') === 0) {
      var id = url.slice('/api/conditions/'.length).split('?')[0];
      var found = data.conditions[decodeURIComponent(id)];
      return found ? respond(found) : missing('Unknown spot: ' + id);
    }

    if (realFetch) return realFetch.apply(null, arguments);
    return missing('Offline demo: ' + url);
  };
})();
"""

BANNER = """<div id="demo-banner" class="banner banner-demo">
  <strong>Frozen demo snapshot.</strong> Every number below is synthetic data
  generated on {stamp}, not a real forecast &mdash; the shapes are physically
  plausible, the values are invented. The interface, the scoring model and the
  safety gate are the real ones. Run it against live NOAA, NDBC, USGS and
  Open-Meteo data with <code>uvicorn app.main:app</code>.
</div>"""

EXTRA_CSS = """
/* The published demo has no scrollable document chrome around it, so the
   sticky header is pinned to the embed viewport instead. */
body { padding-bottom: 2rem; }
.banner-demo { margin-top: 0.75rem; }
"""


async def main() -> None:
    data = await build_data()
    stamp = datetime.now(PACIFIC).strftime("%A %-d %B %Y at %-I:%M %p Pacific")

    styles = (WEB / "styles.css").read_text()
    app_js = (WEB / "app.js").read_text()
    body = body_markup()

    # Replace the server-mode banner with one that explains a frozen snapshot.
    body = re.sub(
        r'<div id="demo-banner".*?</div>',
        BANNER.format(stamp=stamp),
        body,
        count=1,
        flags=re.S,
    )

    payload = json.dumps(data, separators=(",", ":"))
    # </script> inside embedded JSON would close the tag early.
    payload = payload.replace("</", "<\\/")

    page = f"""<title>Crabcast</title>
<style>
@import url("https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap");

{styles}
{EXTRA_CSS}
</style>

{body}

<script>window.__CRABCAST_DEMO__ = {payload};</script>
<script>{FETCH_SHIM}</script>
<script>
{app_js}
</script>
"""

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page)
    print(f"wrote {OUT} — {len(page) / 1024 / 1024:.2f} MB")
    print(f"  spots: {len(data['conditions'])}")
    print(f"  hourly points/spot: {len(next(iter(data['conditions'].values()))['hourly'])}")


asyncio.run(main())
