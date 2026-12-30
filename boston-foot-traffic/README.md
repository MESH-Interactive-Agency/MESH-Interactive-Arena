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
NODES=nodes.json python 2_model.py ../raw ../site
python 4_check_counts.py nodes.json ../site   # compare with city pedestrian counts
```

`stops.csv` is checked in. To refresh it, download the three MBTA files named at the top of `0_transit.py` and run that script.

Set `REL` in `1_fetch_overture.py` to the current Overture release; old ones are removed after about two months.

## Data and proxies

| Signal | Source | Note |
|---|---|---|
| Streets, paths, stops, buildings, businesses | Overture Maps 2026-12-16 (includes OpenStreetMap) | open data, no key |
| Subway riders | MBTA gated entries, Oct 2025 to Sep 2026, via worldrankd.com | `stations.csv` |
| Commuter rail riders | 2024 daily boardings, via Wikipedia | main in-city stations |
| Bus and surface trolley riders | MBTA open data, Fall 2025 weekday ons and offs per stop | `stops.csv`, built by `0_transit.py` |
| Residents, workers | building volume and type | residents scaled to about 675,000 |
| Shop visits | typical daily visits by category | assumed weights in `2_model.py` |

Trips go from each origin to destinations within 1.2 km, decaying with distance (350 m scale), along the
shortest walk. Red is the top 5% of street length, yellow the next 13%, green the rest.

## Check against real counts

`city_counts.csv` holds pedestrians counted at 114 junctions, from City of Boston turning movement count sheets
(public archive at scerisecm.boston.gov, Traffic Counts, type TMC; 7am-7pm on weekdays, 2025-2026).
The counts were not used to build or tune the model.

| | Junctions | Rank correlation |
|---|---|---|
| All | 114 | 0.83 |
| Back Bay and downtown | 66 | 0.87 |
| East Boston | 12 | 0.64 |
| Dorchester | 21 | 0.57 |

| Map colour | Junctions | Median people per hour | Middle half |
|---|---|---|---|
| Red | 57 | 676 | 334-1,221 |
| Yellow | 45 | 124 | 66-196 |
| Green | 12 | 47 | 33-89 |

The city chose these junctions, so they lean toward Back Bay and busy streets. Of 151 sheets read, 24 were left out:
some count pedestrians only at rush hour, others failed the check that rows add up to the printed total.

## Limits

- Scores are ranks, not people per day.
- `3_sensitivity.sh` halves/doubles each input: 93-97% of red streets stay red (90% with much shorter walks); no shop moves from red to green.
- Weekday average only: no time of day, season, events or indoor concourses.
- `curated_businesses.json` is a hand-filtered list. Shops can still be closed, moved or missing. Competitors outside city limits aren't included.
