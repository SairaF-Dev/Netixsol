# Live deployment on GitHub Codespaces

Live link: https://dukaanai-live-5g4wggrw79xjc476-8016.app.github.dev/ (codespace `dukaanai-live`)

DukaanAI runs in a GitHub Codespace (2 cores, 8 GB):

- **PostgreSQL 16** in Docker (`docker compose up -d db`). Its data lives in a Docker volume, so the demo
  shops and any new sign-ups stay when the codespace stops and starts again.
- **The web app** (FastAPI + uvicorn) runs on the codespace itself on port 8016, as the limited database
  user `dukaan_app`, so row-level security keeps shops apart exactly as on a laptop.

The app runs outside Docker here because containers inside a codespace cannot reach PyPI to install
packages (we hit this in Week 15); the codespace itself can.

## Pages (port 8016)

| Page | Path |
| :--- | :--- |
| Landing page | `/` |
| Sign up (new shop, about 3 minutes) | `/onboarding` |
| Log in | `/login` |
| Owner dashboard | `/app` |
| Supplier bills | `/app/bills` |
| Catalogue import | `/app/import` |
| API docs | `/docs` |
| Health | `/health` |

Demo login: `ayesha@noor-boutique.example` (Noor Boutique owner), password `demo-pass-123`.
All demo logins: [synthetic_data.md](synthetic_data.md). All data is synthetic.

## Create the codespace (once)

1. GitHub → **Settings → Codespaces → Secrets → New secret**: name `GEMINI_API_KEY`, your
   Google AI Studio key, repository `SairaF-Dev/Netixsol`. Without it everything works except reading
   bill and price-list photos.
2. On the repository: **Code → Codespaces → … → New with options**.
3. Branch `main`, dev container **Week16 DukaanAI**, machine **2-core**.
4. Setup runs by itself (about 5 minutes, [setup.sh](../deploy/codespaces/setup.sh)):
   it writes `.env` with a fresh random `JWT_SECRET`, installs the app, starts PostgreSQL,
   creates the tables and loads the 3 demo shops.
5. The app then starts by itself ([start.sh](../deploy/codespaces/start.sh)).
6. **Ports** tab → port 8016 → right click → **Port visibility → Public**. Copy the forwarded address:
   that is the live link.

## After the codespace sleeps

A codespace stops after a period without activity (set the idle timeout to 4 hours in
GitHub → Settings → Codespaces). The link then shows a GitHub page instead of the app. To bring it back:

1. Open the codespace (or run `gh codespace ssh -c <name> -- echo up`); `start.sh` restarts everything.
2. Port 8016 is private again after a restart: set it to **Public** again.

## Update to the latest code

In the codespace terminal: `git pull`, then `pkill -f "[u]vicorn app.main"` and
`bash Week16/dukaanai/deploy/codespaces/start.sh` (it also runs any new migrations).

## Notes

- Visitors first see GitHub's "You are about to access a development port" notice: click **Continue**.
- `ENVIRONMENT=production` in the codespace `.env`, so the login cookie is sent over https only.
- Only port 8016 is public; PostgreSQL (5433) stays private to the codespace.
- App log: `/tmp/dukaanai.log`.
- On every start, `start.sh` opens the 3 demo dashboards once: the first dashboard of a shop trains its
  forecast (about 15 s on 2 cores) and keeps it in memory, so visitors get the page straight away.
- Free Codespaces time is 120 core-hours a month, which is 60 hours on this 2-core machine.
  Stop the codespace when it is not needed.
