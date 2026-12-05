# ☁️ Deploy to Google Cloud

[← Back to README](../README.md) · [Setup](SETUP.md) · [Evals](EVALS.md)

Run these from the **repository root**. The Docker build context is the root, because the backend image also builds the `Frontend/` console.

```bash
brew install --cask google-cloud-sdk && gcloud auth login
PROJECT_ID=vakriti-proto BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX ./Backend/infra/bootstrap.sh
PROJECT_ID=vakriti-proto ./Backend/infra/deploy.sh
cd Backend && uv run python infra/agent_engine_deploy.py --project vakriti-proto --bucket gs://vakriti-proto-doc-vault
cd .. && PROJECT_ID=vakriti-proto ./Backend/infra/deploy.sh   # again, so Cloud Run uses the new Memory Bank
```

The second `deploy.sh` run finds the Agent Engine instance by name and sets `VAKRITI_AGENT_ENGINE`, so lessons go to its Memory Bank. Until then the app runs normally but stores no lessons. The Vector Search index takes 20–40 minutes to deploy after `bootstrap.sh`. Until it is ready, recall uses keyword matching.

| Script | What it does |
|---|---|
| `Backend/infra/bootstrap.sh` | Enables the APIs and creates the service account, the CMEK document vault, Cloud SQL, Firestore and its indexes, the Vertex AI Vector Search index and endpoint, the secrets, BigQuery, the Pub/Sub topics and the budget alerts |
| `Backend/infra/deploy.sh` | Builds the images with Cloud Build, deploys the mock portal and the voice gateway (which also serves the console) to Cloud Run with the Google Cloud memory backend (`VAKRITI_MEMORY_BACKEND=gcp`), and wires two schedulers: daily case tracking, and an hourly export of the audit log and episodic memory to BigQuery (`vakriti.audit_events`, `vakriti.memory_episodic`) |
| `Backend/infra/agent_engine_deploy.py` | Deploys the ADK Case Supervisor mesh to Vertex AI Agent Engine, with managed sessions and Memory Bank. The same Memory Bank holds the harness's lessons |
| `Backend/infra/backend.Dockerfile` | Voice gateway + console image (`docker build -f Backend/infra/backend.Dockerfile .`) |
| `Backend/infra/portal.Dockerfile` | Mock state portal image |

## Where state lives

![Animated memory flow](images/memory-flow.svg)

| State | Google Cloud | Locally (`VAKRITI_MEMORY_BACKEND=local`) |
|---|---|---|
| Cases, hash-chained audit log | Cloud SQL Postgres | SQLite |
| Semantic memory (scheme rules, rates, hospitals, glossary) | Fact documents in Firestore (`memory_semantic`); vectors in Vertex AI Vector Search (`vakriti-semantic`, streaming updates, one restrict per namespace). Embedded with `gemini-embedding-001` | SQLite, similarity computed in process |
| Lessons from failed or degraded steps | Vertex AI Memory Bank on the Agent Engine instance, which merges near-duplicates | SQLite (`lesson` namespace) |
| Episodic memory | Firestore (`memory_episodic`), copied hourly to BigQuery (`vakriti.memory_episodic`) | SQLite |
| Procedural memory | Firestore (`memory_procedural`), updated in a transaction | SQLite |
| Officer chat sessions, long-term officer memory | Agent Engine sessions and Memory Bank | ADK in-memory services |
| Documents | Cloud Storage with a CMEK key | `./vault` folder |
| Live voice sessions, event bus, human checkpoints, undo timers | In process (see below) | In process |

Recall falls back to keyword matching when embeddings are off (`VAKRITI_MEMORY_EMBEDDINGS=false`), or when embeddings or Vector Search are unreachable.

**Cost note.** A deployed Vector Search endpoint runs continuously: about US$70 a month on one `e2-standard-2` replica. Firestore, Memory Bank and BigQuery load jobs are usage-billed and cost little at prototype volume. To stop the endpoint charge, undeploy the index: `gcloud ai index-endpoints undeploy-index <endpoint> --deployed-index-id=vakriti_semantic --region=asia-south1`.

## Prototype limits

These are deliberate choices for the prototype:

- **Single instance.** The backend runs as one Cloud Run instance (`max-instances=1`) because live sessions, human checkpoints and undo timers live in memory. To scale out, move the event bus and checkpoints to Pub/Sub and Memorystore.
- **Illustrative rules.** Scheme thresholds and package rates in `Backend/app/rules/schemes/*.yaml` must be checked against the current Government Orders before any pilot.
- **No real portals.** Real state portals are never automated in the prototype. The `PortalAdapter` interface is where live adapters plug in after a pilot agreement.
