# Live deployment on GitHub Codespaces

Live link: https://raftar-live-69rj995jx6vphr6xx-8015.app.github.dev/

The real-time platform runs in a GitHub Codespace (4 cores, 16 GB) with Docker Compose:
OSRM with the Lahore road graph, Redis, the API, the dispatcher, Prometheus and Grafana.
A simulated evening runs in a loop, so the map is busy whenever someone opens the link:
800 riders, 25,000 orders a day, 6x speed, 17:00 to 23:00 in one real hour, then again.

## Pages (port 8015)

| Page | Path |
| :--- | :--- |
| Start page | `/` |
| Operations live map | `/static/ops.html` |
| Rider view | `/static/rider.html` |
| Customer tracking | `/static/track.html?order=<id>` (links from the ops page) |
| Management KPIs, tomorrow's demand, savings | `/static/kpis.html` |
| Ride with your phone (real GPS, open it on a phone) | `/static/phone.html` |
| Health | `/health` |

Grafana is on port 3001 (anonymous viewer).

## Create the codespace (once)

1. On GitHub: **Code → Codespaces → … → New with options**.
2. Branch `main`, dev container **Week15 RaftarExpress**, machine **4-core**.
3. Setup runs by itself (about 10 minutes): it downloads OpenStreetMap Pakistan, clips Lahore,
   compiles the OSRM graph and builds the real-time image.
4. When it finishes, the stack and the simulation start by themselves.
5. **Ports** tab → port 8015 → right click → **Port visibility → Public**. Copy the forwarded address:
   that is the live link.

## After the codespace sleeps

A codespace stops after a period without activity (set the idle timeout to 4 hours in
GitHub → Settings → Codespaces). The link then shows a GitHub page instead of the app. To bring it back:

1. Open the codespace (or run `gh codespace ssh -c <name> -- echo up`); `start.sh` restarts everything.
2. Port 8015 is private again after a restart: set it to **Public** again.

## Notes

- Visitors first see GitHub's "You are about to access a development port" notice: click **Continue**.
- The customer chat uses the template replies (the lean real-time image has no Gemini SDK);
  every answer still comes from the live order.
- Restart the simulation by hand: `bash deploy/codespaces/start.sh` (log: `/tmp/raftar-sim.log`).
- Free Codespaces time is 120 core-hours a month, which is 30 hours on this 4-core machine.
  Stop the codespace when it is not needed.
