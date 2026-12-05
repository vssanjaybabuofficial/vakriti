"""Deploy the ADK Case Supervisor (app.agents.adk_app.root_agent) to Vertex AI Agent Engine so it can be
registered in Gemini Enterprise for district officers.

cd backend && uv run python ../infra/agent_engine_deploy.py --project $PROJECT_ID --bucket gs://$PROJECT_ID-doc-vault
Note: point VAKRITI_DATABASE_URL at a Cloud SQL instance reachable from Agent Engine (public IP + connector or PSC).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import vertexai
from vertexai import agent_engines

from app.agents.adk_app import root_agent

p = argparse.ArgumentParser()
p.add_argument("--project", required=True)
p.add_argument("--location", default="us-central1")
p.add_argument("--bucket", required=True, help="staging bucket gs://...")
a = p.parse_args()

vertexai.init(project=a.project, location=a.location, staging_bucket=a.bucket)
app = agent_engines.AdkApp(agent=root_agent, enable_tracing=True)
remote = agent_engines.create(
    agent_engine=app,
    display_name="Vakriti Case Supervisor",
    requirements=["google-adk", "google-cloud-aiplatform[agent_engines,adk]", "sqlalchemy", "asyncpg", "aiosqlite",
                  "pyyaml", "pydantic-settings"],
    extra_packages=[str(Path(__file__).resolve().parents[1] / "backend" / "app")],
)
print("Agent Engine resource:", remote.resource_name)
print("Register it in Gemini Enterprise: Agents > Add agent > Agent Engine > paste the resource name.")
