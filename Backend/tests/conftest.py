import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("VAKRITI_USE_VERTEX", "false")
os.environ.setdefault("VAKRITI_MEMORY_EMBEDDINGS", "false")  # offline: keyword recall
os.environ.setdefault("VAKRITI_SECRETS_BACKEND", "env")  # offline: no Secret Manager in tests
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.store.repo import Repo

GOOD_FACTS = {
    "beneficiary_name": "Murugesan", "state": "TN", "ration_card_number": "333012345678",
    "annual_family_income": 90000, "hospital": "Rajiv Gandhi GH", "package": "Cardiac CABG",
    "claim_amount": 120000,
}


@pytest.fixture
async def repo(tmp_path):
    r = Repo(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    await r.init()
    yield r
    await r.close()
