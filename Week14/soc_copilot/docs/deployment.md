# Deployment

## A. Laptop (Docker Desktop)

```powershell
cd Week14\soc_copilot
docker compose up -d redpanda opensearch grafana
.venv\Scripts\python scripts\rebuild.py                         # simulated week -> incidents
.venv\Scripts\python -m uvicorn soc.api.main:app --port 8014     # API + React app
```
Open **http://localhost:8014** (analyst app) and **http://localhost:3000** (Grafana).
Everything in containers instead: `docker compose up -d` then `docker compose --profile replay run --rm replay`.
React dev server with hot reload: `cd web && npm run dev` → http://localhost:5173 (calls the API on 8014).
Backup UI (Streamlit): `.venv\Scripts\streamlit run app\analyst_app.py` → http://localhost:8501.

## B. Live link: GitHub Codespaces (free)

The codespace runs the same stack: Redpanda + OpenSearch + Grafana in Docker, and the API serving the React app on port 8014.

**1 · Secrets (once).** GitHub → your profile → **Settings → Codespaces → Secrets → New secret**, repository `Netixsol`:
| Name | Value |
|---|---|
| `LLM_API_KEY` | your Gemini key (Google AI Studio). **Already exists if you set up the Week13 codespace**: the same secret serves both, so you can keep it. |
| `SOC_LLM_API_KEY` | optional: a Gemini key only for this project; used instead of `LLM_API_KEY` when set (keeps the two projects' quotas apart) |
| `LLM_FALLBACK_API_KEY` | optional: your Groq key |

**2 · Create the codespace.** Repository page → **Code → Codespaces → ⋯ → New with options**:
* Branch `main`, Dev container configuration **"Week14 SOC Copilot"**, machine type **4-core**.
* Wait for the setup (first time about 8-12 minutes: libraries, React build, containers, and the simulated week replayed through Kafka into OpenSearch). Watch it in the terminal "Creation log".

**3 · Make the link public.** In the codespace: **Ports** tab → port **8014** → right-click → **Port Visibility → Public**.
Copy the forwarded address (`https://<name>-8014.app.github.dev`). That is the live link. Port 3000 (Grafana) works the same way if you want to share it.

**4 · Check.** Open the link: the Overview page shows 3 incidents and 19 analyst-queue alerts.

### Keeping it alive
* A codespace **stops after the idle timeout** (default 30 minutes; set it to the maximum, 240 min, in Settings → Codespaces → Default idle timeout). The link then shows a GitHub sign-in or 404.
* To wake it: open the codespace (GitHub → Codespaces → the codespace → Open). `start.sh` restarts the containers and the app; set port 8014 to **Public** again (visibility resets to private).
* The free plan includes a monthly quota of core-hours; a 4-core machine uses it 4× faster. Stop the codespace when you are not presenting.

### Notes
* The saved Copilot investigations, reports and the LLM answer cache are in git, and event / alert / incident ids are content hashes, so the deployed app shows the same incidents and the evidence links resolve.
* The analyst app uses a built-in demo API key. Anyone with the public link can use the app (simulated data only; a new investigation spends your Gemini quota). Make the port private again after the review.
