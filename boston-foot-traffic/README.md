# Boston foot traffic map

Zoomable map of Boston streets coloured by estimated foot traffic, with walk-in service
businesses on top: copy/print, dry cleaning, laundry, tailor/shoe repair, ship/mail.

- **Call list**: shops on yellow or green streets, each paired with its nearest red-street competitor.
- **Prime spots**: shops already on red streets.
- **Busy corners**: the busiest intersections, with at least three per neighborhood.

View it: `python3 -m http.server -d site 8000`, then open http://localhost:8000

## Rebuild

```bash
cd pipeline && pip install -r requirements.txt && mkdir -p ../raw
for t in "place places" "segment transportation" "infrastructure base" "building buildings" \
         "division_area divisions" "water base" "land_use base"; do
  set -- $t; python 1_fetch_overture.py $1 $2 ../raw/$1.parquet & done; wait
python 2_model.py ../raw ../site
```

Set `REL` in `1_fetch_overture.py` to the current Overture release; old ones are removed after about two months.

## Data and proxies

| Signal | Source | Note |
|---|---|---|
| Streets, paths, stops, buildings, businesses | Overture Maps 2026-12-16 (includes OpenStreetMap) | open data, no key |
| Subway riders | MBTA gated entries, Oct 2025 to Sep 2026, via worldrankd.com | `stations.csv` |
| Commuter rail riders | 2024 daily boardings, via Wikipedia | main in-city stations |
| Bus and surface trolley riders | flat assumption: 45 and 1,000 boardings per stop | weakest input |
| Residents, workers | building volume and type | residents scaled to about 675,000 |
| Shop visits | typical daily visits by category | assumed weights in `2_model.py` |

Trips go from each origin to destinations within 1.2 km, decaying with distance (350 m scale), along the
shortest walk. Red is the top 5% of street length, yellow the next 13%, green the rest.

## Limits

- Scores are ranks, not people per day, and **have not been checked against street counts**.
- `3_sensitivity.sh` halves/doubles each input: 93-97% of red streets stay red; no shop moves from red to green.
- Weekday average only: no time of day, season, events or indoor concourses.
- `curated_businesses.json` is a hand-filtered list. Shops can still be closed, moved or missing. Competitors outside city limits aren't included.
