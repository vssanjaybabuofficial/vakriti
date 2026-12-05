"""Deploy the ADK Case Supervisor (app.agents.adk_app.root_agent) to Vertex AI Agent Engine so it can be
registered in Gemini Enterprise for district officers.

cd Backend && uv run python infra/agent_engine_deploy.py --project $PROJECT_ID --bucket gs://$PROJECT_ID-doc-vault
Note: point VAKRITI_DATABASE_URL at a Cloud SQL instance reachable from Agent Engine (public IP + connector or PSC).

Agent Engine gives the deployed AdkApp a managed VertexAiSessionService (officer chat history survives restarts
and is shared across replicas) and Vertex AI Memory Bank (long-term memories, read by the supervisor's
preload_memory tool and written by its after-agent callback). The same Memory Bank holds the harness's lessons:
re-run deploy.sh afterwards so Cloud Run picks up this instance (VAKRITI_AGENT_ENGINE).

The agent runs as the vakriti-run service account and uses the same Firestore + Vector Search memory as Cloud Run;
the VAKRITI_VECTOR_* values are forwarded from your environment if set.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import vertexai
from vertexai import agent_engines

from app.agents.adk_app import root_agent

p = argparse.ArgumentParser()
p.add_argument("--project", required=True)
p.add_argument("--location", default="us-central1")
p.add_argument("--bucket", required=True, help="staging bucket gs://...")
a = p.parse_args()
env = {"VAKRITI_USE_VERTEX": "true", "VAKRITI_GCP_PROJECT": a.project, "VAKRITI_GCP_LOCATION": a.location,
       "VAKRITI_MEMORY_BACKEND": "gcp"}
env |= {k: v for k, v in os.environ.items() if k.startswith("VAKRITI_VECTOR_") and v}

vertexai.init(project=a.project, location=a.location, staging_bucket=a.bucket)
app = agent_engines.AdkApp(agent=root_agent, enable_tracing=True)
remote = agent_engines.create(
    agent_engine=app,
    display_name="Vakriti Case Supervisor",
    requirements=["google-adk", "google-cloud-aiplatform[agent_engines,adk]", "sqlalchemy", "asyncpg", "aiosqlite",
                  "google-cloud-firestore", "google-cloud-secret-manager", "pyyaml", "pydantic-settings"],
    extra_packages=[str(Path(__file__).resolve().parents[1] / "app")],
    env_vars=env,
    service_account=f"vakriti-run@{a.project}.iam.gserviceaccount.com",
)
print("Agent Engine resource:", remote.resource_name)
print("Re-run infra/deploy.sh so Cloud Run stores lessons in this instance's Memory Bank.")
print("Register it in Gemini Enterprise: Agents > Add agent > Agent Engine > paste the resource name.")
