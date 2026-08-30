# Crabcast

**Crab snaring conditions for the Northern California coast.**

Shore crabbing here is a planning problem with a safety problem sitting on top
of it. Whether it is worth driving to Doran Beach depends on surf, tide, wind,
water temperature, river runoff and light — six things published by four
different agencies in four different formats and three different unit systems.
Whether you should be standing on the rocks at Salt Point at all depends on
swell period, which is the number nobody checks.

Crabcast pulls all of it together for 33 shore-accessible spots between the
Oregon border and Monterey, and answers two questions separately:

* **Is it safe?** A risk assessment driven by surf height, swell period and the
  ground you are standing on. This is a hard cap on everything else.
* **Is it worth going?** A weighted score across nine factors, each of which
  shows its own sub-score and explains itself in a sentence.

<p align="center">
  <em>33 spots · 5 public data sources · no API keys · no build step</em>
</p>

---

## See it running

A frozen demo, built from the offline dataset and served as one self-contained
HTML file with no backend behind it:

```bash
python scripts/build_demo.py   # writes ../demo/crabcast-demo.html
```

The build embeds the synthetic dataset and swaps `fetch` for a shim answering
the same routes, so the page runs the real `app.js` and the real stylesheet
unmodified. The demo is the app, not a mock-up of it, and cannot drift from it.

## Quick start

```bash
cd crabcast
pip install -r requirements.txt

# Live data from NOAA, NDBC, USGS and Open-Meteo:
uvicorn app.main:app --reload

# Or with no network at all, on synthetic data:
CRABCAST_DEMO=1 uvicorn app.main:app --reload
```

Then open <http://127.0.0.1:8000>.

Run the tests with `pytest` from the `crabcast/` directory. The suite is 132
tests and needs no network: upstream formats are pinned with fixtures in the
real wire format, and the end-to-end tests run against the offline sources.

---

## Why these factors

The score is a weighted mean of nine factors. Weights are published at
`/api/model` because a score you cannot interrogate is worth nothing.

| Factor | Weight | What it is really measuring |
| --- | ---: | --- |
| **Surf** | 0.30 | Whether the technique works at all. Surf rolls your weight, buries the snare and puts slack in the line. Snaring stops working around 4–5 ft, well before it becomes dangerous. |
| **Tide** | 0.22 | Water level (crab follow the tide up to feed) plus exchange (some current moves scent, too much bows your line into something you cannot feel a bite through). |
| **Wind** | 0.13 | A casting and line-management problem. Offshore wind cleans up the surf face; onshore piles on chop. |
| **Water temp** | 0.09 | Dungeness feed best around 48–56 °F. Hard upwelling into the low forties slows them; a warm lull pushes them deeper. |
| **Sea state** | 0.08 | Clean mid-period groundswell comes in sets with lulls you can fish. Short chop is relentless; very long period surges and sucks back. |
| **Light & moon** | 0.07 | Crab move shallow after dark. The change of light at dusk is the most reliable thing about shore crabbing. |
| **River runoff** | 0.06 | After a storm the Eel or the Klamath shuts the beaches either side of the mouth for days. No marine forecast anywhere tells you this. |
| **Weather** | 0.03 | Barely moves crab. Moves whether you last four hours on a beach at night, which comes to the same thing. |
| **Pressure** | 0.02 | The softest signal in the model. It is here because people watch it. |

Factors whose inputs are missing are **not** scored as average. Their weight is
removed, the rest renormalised, and the leftover share reported as `coverage`
so the app can say how much of the picture is actually backed by data.

### Spot-aware, not just point-aware

The same open-ocean swell means different things in different places, so each
spot carries the metadata that translates it:

* **Shelter sectors.** Bodega Head blocks northwest swell from Doran Beach, so
  a 10 ft NW swell arrives as about 3 ft. A 10 ft *south* swell arrives as 10 ft.
  With no swell direction available, the app assumes no shelter — guessing in
  the optimistic direction is how people get hurt.
* **Shore type.** Sand, cobble, rock, jetty, pier and harbour each score surf
  differently and carry different risk. From a pier you are above the surf
  dropping into deep water; on a rock bench you are in it.
* **Shore aspect.** Which way the beach faces, so the app can tell offshore
  wind from onshore.
* **River thresholds.** Per-spot blowout discharge, because the Eel and the
  Noyo are an order of magnitude apart.
* **What you will actually catch.** Dungeness thin out markedly south of Point
  Reyes. They are still taken off Pacifica, but around Monterey Bay a
  shore-caught crab is almost always a red rock crab, so the rules card leads
  with rock crab there rather than implying a beach fishery that barely exists.

Monterey Bay is the clearest demonstration of why this matters. A 14 ft
northwest groundswell arrives at full height on the open coast at Half Moon Bay
and Marina, but the peninsula wraps around the south end of the bay: the same
swell reaches Moss Landing at 8.4 ft, Santa Cruz Wharf at 4.2 ft, and Monterey
Wharf — which faces *north* — at 1.7 ft. Monterey Wharf is the spot to drive to
when the entire coast is closed out.

### Coverage

| Region | Counties | Buoy | Tide reference |
| --- | --- | --- | --- |
| North Coast | Del Norte, Humboldt | 46027, 46022 | Crescent City, North Spit |
| Mendocino & Sonoma | Mendocino, Sonoma | 46014, 46013 | Arena Cove, Point Reyes |
| Bay Area coast | Marin, San Francisco, San Mateo | 46026, 46012 | San Francisco |
| Monterey Bay | Santa Cruz, Monterey | 46092, 46042 | Monterey |

Spots between harmonic stations borrow the nearest one and are flagged in the
UI, since the shape of the curve is right but the timing drifts.

## The safety model

Surf height alone does not predict what gets people killed on this coast.
Swell **period** does. The energy in a wave grows with its period, and
long-period groundswell arrives in widely spaced sets with long lulls — which
is exactly what lures somebody down onto a low rock bench before the set that
takes them off it.

So risk accumulates in points: surf height sets the base, period escalates it,
shore type modifies it, and a flooding tide against rock adds the risk of being
cut off from your exit.

| Level | Meaning | Score cap |
| --- | --- | ---: |
| Low | Normal coastal caution. | 100 |
| Use caution | Watch the water 20 minutes before committing. | 88 |
| Dangerous | Stay off rocks, jetties and the lower beach. | 38 |
| Do not go | Do not fish the open coast today. | 12 |

The cap is the point. Salt Point at 6.6 ft and 13 seconds scores **59** on
fishing merit and **12** after the gate, with the banner explaining why. A
perfect tide on a lethal day is still a lethal day.

Two deliberate asymmetries:

* **A missing wave reading defaults to caution, never to calm.** A buoy that
  has lost its wave sensor must not read as flat.
* **A pier is never rated worse than "use caution".** Piers close in big swell,
  but they are not the rock bench that kills people, and over-warning on the
  safe option pushes people toward the unsafe one.

## Data sources

All free, all public, no API keys, no accounts.

| Source | What it gives | Refresh |
| --- | --- | --- |
| [NDBC](https://www.ndbc.noaa.gov/) buoys | Measured wave height, dominant and swell period, swell direction, wind, water and air temp, barometric tendency | 10 min |
| [NOAA CO-OPS](https://tidesandcurrents.noaa.gov/) | Tide predictions (highs/lows plus the hourly curve) and station water temperature | 6 h |
| [Open-Meteo](https://open-meteo.com/) marine + weather | Hourly forecast grids: waves, swell, sea surface temp, wind, precipitation, pressure, visibility | 30 min |
| [USGS NWIS](https://waterservices.usgs.gov/) | River discharge for the freshwater plume | 30 min |
| Computed locally | Sunrise, sunset, civil twilight, moon phase | — |

The buoy is preferred for **right now** because it is a measurement rather than
a model; the forecast grid takes over for every future hour, and fills any gap
a broken buoy sensor leaves. Every value carries its provenance and the UI
shows which sources answered, which failed, and how stale the cache is.

### Failure is normal

On any given morning one of these is down. The rules:

* Fetch everything concurrently; one slow source never holds up the others.
* A failed source costs you its factor, not the page.
* An expired value beats an error — the cache serves stale data on a failed
  refresh, and the UI says how old it is.
* Concurrent page views share one upstream fetch, so ten viewers are not ten
  requests to a free public service.
* If *everything* fails, say so explicitly. An empty page reads as flat calm.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/spots` | Every spot, north to south, with its metadata |
| `GET /api/conditions/{spot_id}?days=5` | Current rating, hourly outlook, fishing windows, tides, sun/moon, rules, source health |
| `GET /api/leaderboard?days=2` | Every spot scored right now, best first |
| `GET /api/regulations/{spot_id}` | Season, limits, management zone, official links |
| `GET /api/model` | The weights, verdict bands and safety caps |
| `GET /api/health` | Liveness and cache stats |

### Fishing windows

Hourly ratings are grouped into contiguous runs above the score threshold,
excluding anything the safety model rates dangerous, then cut into
session-sized blocks of at most eight hours around each local peak. Three days
of good weather is real, but "go any time this week" is not a plan.

## Regulations

The app computes the *framework* — which management zone a spot is in, whether
the date falls inside the normal recreational Dungeness season (first Saturday
in November through July 30), the standing size and bag limits — and attaches
the official links and hotlines to every answer.

It does **not** know the live closure state, and says so on every response.
California crab rules change inside a season: openers get delayed for whale
entanglement risk or domoic acid, and public health advisories are issued
independently. Call CDFW at (831) 649-2801 and CDPH at (800) 553-4133 before
you go.

One point matters especially here. Recreational **trap** restrictions under the
entanglement programme have historically left hook-and-line gear — including
crab snares — available when traps are not. That is exactly when a snaring app
earns its keep, and exactly when you must confirm the current rule rather than
trust a cached summary.

## Layout

```
crabcast/
├── app/
│   ├── main.py           FastAPI routes
│   ├── conditions.py     Aggregator: sources → snapshots → verdict
│   ├── scoring.py        Safety model and the nine factors
│   ├── spots.py          The 33 spots and their metadata
│   ├── regulations.py    Season, zones, limits
│   ├── astronomy.py      Sun and moon, computed locally
│   ├── cache.py          TTL cache with stale-on-error
│   ├── http.py           Shared client with backoff
│   └── sources/          One module per upstream + the offline generator
├── web/                  index.html, styles.css, app.js — no build step
└── tests/                132 tests, no network required
```

The front end is deliberately three static files and no framework: this is a
page you might load on a phone with one bar of signal at a trailhead. Charts
are hand-rolled SVG for the same reason.

---

## Read this before you use it

Crabcast is a planning aid built on public data. It is **not** a safety system,
a forecast of record, or legal advice.

The weights and curves encode conventional shore-crabbing practice for this
coast. They are tuned by judgement, not fitted to catch data, and reasonable
people will disagree with them — which is why they are published rather than
buried.

Sneaker waves kill people on this coast every year, including on days that look
calm from the parking lot. Check the
[National Weather Service](https://www.weather.gov/mtr/) forecast and the
current [CDFW crab regulations](https://wildlife.ca.gov/Fishing/Ocean/Regulations/Crab)
before you go. Watch the water for twenty minutes before you commit to a spot.
Never turn your back on the ocean.
