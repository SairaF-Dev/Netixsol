# 10-minute demo script

Two browser windows:

- **Portal** (Days 1–5 results): https://sairafatima193-raftar-ai-logistics-platform.static.hf.space
- **Live platform** (Day 5): https://raftar-live-69rj995jx6vphr6xx-8015.app.github.dev/ (Codespaces) or `http://localhost:8015/`

The brief asks for eight moments; each one is marked **[1]** to **[8]**.

## Before recording (about 5 minutes before)

```powershell
docker compose up -d redis osrm api dispatcher prometheus grafana
# start the simulated city at 18:00, 6x speed, 800 riders, so the dinner peak is under way
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m raftar.realtime.fleet_sim --riders 800 --orders-per-day 25000 --speed 6 --minutes 30 --start 2026-04-14T18:00:00
```

Let it run 3–4 minutes so the map is full and a few repositioning moves have happened. For chat replies written by the assistant (not the template), run the API from the venv with `GEMINI_MODEL=gemini-3.5-flash-lite` instead of the container. Check once that a chat reply comes back within a few seconds.

Have these tabs open: portal Address geocoder, portal Route planning, live Ops map, live KPIs, Grafana.

## Timeline

| Time | Screen | Show | Say (short) |
| :--- | :--- | :--- | :--- |
| 0:00–0:45 | Portal overview | The four days of work in one place | "RaftarExpress: 25,000 orders a day in Lahore, 800 riders, 15 hubs. Lost riders, ETAs that are always wrong, cash orders refused at the door. Here is the platform that fixes that, and what it saves." |
| 0:45–1:45 | Portal → Address geocoder | **[1]** Type `H# 24/B, 7 wali gali, Jamia Masjid ke samne, Blk G1, Jhr Twn, Lhr` → Find on map | "Addresses here are written like this. The geocoder expands the short forms, finds the landmark and the block, and puts a pin. 95% of 200 test addresses land within 100 m." |
| 1:45–2:45 | Live → Ops map | **[6]** Riders moving, the events feed: new orders assigned in about a second, and an "added to RDR_…'s trip" line | "This is live. 800 riders send their position every 10 seconds over WebSockets. Every 2 seconds the dispatcher first adds orders going the same way to a rider still at the hub, then matches the rest to free riders. Pairing is where most of the saving comes from. In the load test at full scale, 95% of orders had a rider within 2.1 seconds." |
| 2:45–3:45 | Terminal → Customer tracking | Run `python scripts/demo_orders.py`. Open the first link. **[2]** "Arriving in 17–22 min", then the rider marker moving and the range updating | "The customer gets a range, not one number. It comes from the Day 2 model: nine times in ten the parcel arrives before the top of the range. It updates as the rider moves." |
| 3:45–4:45 | Ops map → held COD table | **[4]** The PKR 18,500 order, risk 21%, held. Open its tracking page: "On hold". Press Confirm on the ops page; it goes back to the queue and gets a rider | "This cash order is risky: high value, an address we could barely place, an area with many refusals. Instead of sending a rider for nothing, we hold it and ask the customer to confirm." |
| 4:45–5:45 | Tracking page chat | **[7]** Click "Mera parcel kahan hai?". Then type "bas 2 minute bol do" | "The agent answers from the live order. It cannot invent a time: every number in the reply is checked against the order before it is sent." |
| 5:45–6:30 | Ops map events | **[6]** A "Moving 4 riders Gulberg → DHA" line, the blue markers heading off | "Every 20 minutes the reinforcement-learning policy looks at idle riders and the next 40 minutes of demand, and moves riders before the queue builds. It helped most at dinner and before iftar, and it does nothing in quiet hours." |
| 6:30–7:15 | Live → KPIs → Tomorrow's demand | **[3]** The heatmap, switch to 19:00–20:00 | "Tomorrow's orders by area, hour by hour, from the Day 2 forecast. The city total for each hour was within 4% of what happened. This is how hubs plan shifts." |
| 7:15–8:15 | Portal → Route planning | **[5]** Rider's own order (152.7 km) vs the optimized route (72.3 km), all three express parcels on time | "One rider, 18 parcels. The order the rider chose: 153 km and two express parcels late. The optimized route: 72 km, every promise kept." |
| 8:15–9:30 | Live → KPIs → Platform vs current operations | **[8]** The table and the savings line | "We compared the platform with today's operations on the same 10 simulated days. Today's dispatchers are good, so the gain is honest, not huge: 3% cheaper per order, 10% fewer failed cash deliveries, the same on-time rate with about 25 fewer riders. That is about PKR 6.8 million a month, between 5.3 and 8.5 depending on assumptions. Before rolling out, a 21-day switchback A/B test across the hubs confirms it on real orders." |
| 9:30–10:00 | Grafana | Pings per second, dispatch time | "It runs with Docker Compose, Prometheus and Grafana, with CI on every push. Thank you." |

## If something goes wrong

- **Chat takes long or says "Standard reply":** the Gemini free tier is out of requests. The template reply is still correct; say "when the assistant is unavailable, the customer still gets the right answer from a template."
- **No repositioning line in the feed:** moves happen every 20 simulated minutes (about 3 real minutes at 6x) and only when the policy sees a gap. Skip to the KPI tile "Riders moved to busier hubs".
- **No held COD order:** run `scripts/demo_orders.py` again; the second order is always held.
