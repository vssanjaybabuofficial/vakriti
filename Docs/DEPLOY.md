# ☁️ Deploy to Google Cloud

[← Back to README](../README.md) · [Setup](SETUP.md) · [Evals](EVALS.md)

Run these from the **repository root**. The Docker build context is the root, because the backend image also builds the `Frontend/` console.

```bash
brew install --cask google-cloud-sdk && gcloud auth login
PROJECT_ID=vakriti-proto BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./Backend/infra/bootstrap.sh
PROJECT_ID=vakriti-proto ./Backend/infra/deploy.sh
cd Backend && uv run python infra/agent_engine_deploy.py --project vakriti-proto --bucket gs://vakriti-proto-doc-vault
```

| Script | What it does |
|---|---|
| `Backend/infra/bootstrap.sh` | Enables the APIs and creates the service account, the CMEK document vault, Cloud SQL, the secrets, BigQuery, the Pub/Sub topic and the budget alerts |
| `Backend/infra/deploy.sh` | Builds the images with Cloud Build, deploys the mock portal and the voice gateway (which also serves the console) to Cloud Run, and wires the tracking scheduler |
| `Backend/infra/agent_engine_deploy.py` | Deploys the ADK Case Supervisor mesh to Vertex AI Agent Engine |
| `Backend/infra/backend.Dockerfile` | Voice gateway + console image (`docker build -f Backend/infra/backend.Dockerfile .`) |
| `Backend/infra/portal.Dockerfile` | Mock state portal image |

## Prototype limits

These are deliberate choices for the prototype:

- **Single instance.** The backend runs as one Cloud Run instance (`max-instances=1`) because live sessions, human checkpoints and undo timers live in memory. To scale out, move the event bus and checkpoints to Pub/Sub and Memorystore.
- **Illustrative rules.** Scheme thresholds and package rates in `Backend/app/rules/schemes/*.yaml` must be checked against the current Government Orders before any pilot.
- **No real portals.** Real state portals are never automated in the prototype. The `PortalAdapter` interface is where live adapters plug in after a pilot agreement.
