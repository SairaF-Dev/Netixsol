# User guides

Four screens, one for each kind of user. All of them are served by the real-time API: open `http://localhost:8015/` (or the live link) and use the tabs at the top. The clock at the top right is the simulated time; a green dot means the screen is connected.

## Operations team: Ops map (`/static/ops.html`)

**What you see**

- **Map:** every rider online, coloured by status: free, going to hub, waiting at hub, delivering, moving to busier hub. Hubs are the square markers. Click a rider to open their job.
- **Tiles:** orders today (waiting / on the road), delivered and on-time share, order-to-rider time (95% of orders get a rider within this time), average ETA error, COD orders flagged and held, riders moved by the repositioning policy.
- **COD orders held for confirmation:** high-risk cash orders that have not been sent out. Each row shows the order value and the risk score.
- **Live events:** new orders, assignments with their dispatch time, pickups, deliveries (marked "late" if past the quote), repositioning moves.

**What to do**

- **Held COD order:** call the customer. If they confirm, press **Confirm**; the order goes back into the queue and gets a rider within seconds. If they want to prepay, the customer can do it from the tracking page chat. Don't confirm an order you could not reach the customer for.
- **Many orders waiting at one hub:** check the events feed for "Moving N riders" toward that hub. If none is coming and the wait keeps growing, move riders by hand from a quiet hub.
- **A repositioning move looks wrong** (for example, out of a hub that is busy): the policy skips moves when the source hub has no spare riders, but tell the data team; every move is logged in the event stream.

## Riders: Rider view (`/static/rider.html`)

In production this is the rider's phone app; here you can pick any simulated rider.

- **Current job:** hub to collect from, customer drop point, the route, and the ETA the customer was given.
- **Pickup and delivery are automatic.** The app sends your location every 10 seconds. Within 100 m of the hub (once the order is ready) the order is marked picked up; within 80 m of the customer it is marked delivered. You don't need to press anything.
- **"Moving to busier hub":** the system asks you to go to a hub where orders are about to pick up. Ride there and wait; your next job will most likely come from that hub.
- **Cash orders:** collect the amount shown. Orders that needed confirmation were confirmed before you got them.

## Customers: Tracking page (`/static/track.html?order=<id>`)

- **Arriving in:** a range such as "16–21 min". It updates every few seconds while the rider is on the way. Nine times out of ten the parcel arrives before the top of the range.
- **Steps:** rider assigned → on the way → delivered, with the rider's position on the map.
- **Cash on delivery:** the page shows the amount to pay at the door. If the order says **On hold**, it is waiting for your confirmation: type "confirm" or "haan, cash dunga" in the chat, or ask to pay online.
- **Need help?** Ask in Roman Urdu or English, for example "Mera parcel kahan hai?", "Kitni dair lagegi?", "Address change karna hai". Answers come only from your order's real data; the assistant will not promise a time or amount it cannot see. "Standard reply" under a message means the answer came from a fixed template rather than the assistant.

## Management: KPIs (`/static/kpis.html`)

- **Today so far:** orders and deliveries, on time (inside the quoted range), on time against the old straight-line promise for the same deliveries, ETA error, order-to-rider time, km per order, risky COD orders caught, riders online and moved.
- **Hub load, last hour:** orders against kitchen capacity for each hub. Hubs over capacity are where riders wait and orders run late.
- **Orders per minute:** the live order rate.
- **Tomorrow's demand by area:** the Day 2 forecast for every hexagon (about 0.7 km²) for the next day, as a heatmap. Pick an hour to see where orders will come from at, say, iftar or dinner; the chart shows the city total per hour, with what actually happened as a line. Use it to plan rider shifts per hub. Single hexagons are noisy (often under one order an hour), so plan on areas, not on one cell.
- **Platform vs current operations:** results from the 10 simulated days: cost per order, km, on time, delivery time, failed COD, riders needed, ETA error, and the estimated monthly saving. Details and assumptions are in `day5_impact_report.md`.

**How to read the live numbers:** in the demo, "on time within the quoted range" is close to 100% because simulated riders behave the way the model expects. Use the 10-day comparison for decisions, and the A/B test (`day5_ab_test_design.md`) before a full rollout.

## Monitoring: Grafana (`http://localhost:3001`)

Opens on the "RaftarExpress live" dashboard: pings per second, ping handling time, dispatch time (p50/p95/p99), dispatch cycle time, geofence events, ETA pushes, riders connected, repositioning moves. Raw metrics are in Prometheus at `http://localhost:9090`.
