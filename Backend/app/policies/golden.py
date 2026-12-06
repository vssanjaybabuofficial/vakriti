"""Golden tests (M12): every proposed scheme version is run against the scheme's golden cases
(app/rules/golden/<code>.yaml) before it may be published."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from app.rules.engine import Scheme, evaluate, scheme_from_dict

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "rules" / "golden"


def golden_cases(code: str) -> list[dict[str, Any]]:
    path = GOLDEN_DIR / f"{code.lower()}.yaml"
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text()) or {}
    return list(raw.get("cases") or [])


def run_golden(code: str, body: dict[str, Any] | Scheme) -> dict[str, Any]:
    """{passed, failed, details:[{name, passed, message}]}. A scheme body that cannot be built or evaluated fails."""
    details: list[dict[str, Any]] = []
    try:
        scheme = body if isinstance(body, Scheme) else scheme_from_dict(body)
    except Exception as exc:  # noqa: BLE001
        return {"passed": 0, "failed": 1, "details": [{"name": "scheme parses", "passed": False,
                                                       "message": f"{type(exc).__name__}: {exc}"}]}
    cases = golden_cases(code)
    if not cases:
        details.append({"name": "golden set present", "passed": False,
                        "message": f"no golden cases for {code} (add app/rules/golden/{code.lower()}.yaml)"})
    for case in cases:
        name = str(case.get("name") or "case")
        try:
            decision = evaluate(code, dict(case.get("facts") or {}), scheme=scheme)
        except Exception as exc:  # noqa: BLE001 - an unknown op or a bad value is a failure, not a crash
            details.append({"name": name, "passed": False, "message": f"could not evaluate: {exc}"})
            continue
        expect = str(case.get("expect"))
        failed_ids = {r.rule_id for r in decision.failed_rules}
        missing = [r for r in case.get("failed") or [] if r not in failed_ids]
        ok = decision.outcome.value == expect and not missing
        msg = f"expected {expect}, got {decision.outcome.value}"
        if missing:
            msg += f"; expected failed rules {', '.join(missing)}"
        details.append({"name": name, "passed": ok, "message": "ok" if ok else msg})
    passed = sum(1 for d in details if d["passed"])
    return {"passed": passed, "failed": len(details) - passed, "details": details}
