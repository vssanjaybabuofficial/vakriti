"""C of CHARIOT: the context pack an agent sees for one step.

Built from (in priority order): the agent's authority, the live case state, lessons from recent failures of
the same agent/action (episodic), what happened earlier in this case (episodic), relevant knowledge
(semantic) and known procedures. Rendered within a character budget, lowest-priority sections trimmed
first, PII masked. The digest goes into the step trace so any decision can be tied to exactly what the
model was shown.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.harness.chariot import AUTHORITY
from app.security.masking import mask_payload


@dataclass
class ContextPack:
    agent: str
    action: str
    case: dict[str, Any] = field(default_factory=dict)
    lessons: list[str] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    knowledge: list[str] = field(default_factory=list)
    procedures: list[str] = field(default_factory=list)

    @property
    def authority(self) -> list[str]:
        return sorted(AUTHORITY.get(self.agent, ()))

    def keys(self) -> list[str]:
        return [k for k in ("case", "lessons", "history", "knowledge", "procedures") if getattr(self, k)]

    def render(self, budget: int = 6000) -> str:
        sections: list[tuple[str, list[str]]] = [
            ("YOUR AUTHORITY (only these actions)", [", ".join(self.authority) or "none"]),
            ("CASE STATE", [json.dumps(self.case, ensure_ascii=False, default=str)] if self.case else []),
            ("LESSONS FROM RECENT FAILURES (avoid repeating)", self.lessons),
            ("EARLIER IN THIS CASE", self.history),
            ("RELEVANT KNOWLEDGE", self.knowledge),
            ("KNOWN PROCEDURES", self.procedures),
        ]
        out: list[str] = []
        used = 0
        for title, items in sections:  # priority order: later sections are dropped first
            if not items:
                continue
            header = f"## {title}"
            if used + len(header) + 1 > budget:
                break
            lines = [header]
            used += len(header) + 1
            for item in items:
                if used + len(item) + 3 > budget:
                    break
                lines.append(f"- {item}")
                used += len(item) + 3
            if len(lines) > 1:
                out.extend(lines)
        return "\n".join(out)

    def digest(self, budget: int = 6000) -> str:
        return hashlib.sha256(self.render(budget).encode()).hexdigest()[:16]


def case_view(case: Any) -> dict[str, Any]:
    """The case fields an agent needs, masked. Document URIs are never shown to models."""
    if case is None:
        return {}
    return mask_payload({
        "id": case.id, "status": case.status, "scheme": case.scheme, "language": case.language,
        "facts": case.facts or {},
        "documents": {k: v.get("status") for k, v in (case.documents or {}).items()},
        "decision": {k: (case.decision or {}).get(k) for k in ("outcome", "cited_rules", "missing_documents")}
        if case.decision else None,
        "arn": case.arn, "portal_status": case.portal_status,
    })


async def build_context(memory: Any, agent: str, action: str, case: Any = None, query: str = "",
                        episode_window: int = 5) -> ContextPack:
    pack = ContextPack(agent, action, case=case_view(case))
    if memory is None:
        return pack
    failures = await memory.episodes(agent=agent, action=action, limit=episode_window * 2)
    seen: set[str] = set()
    for e in failures:
        if e["outcome"] != "commit" and e["summary"] not in seen:
            seen.add(e["summary"])
            pack.lessons.append(e["summary"])
        if len(pack.lessons) >= episode_window:
            break
    if case is not None:
        pack.history = [f"{e['agent']} {e['action']}: {e['outcome']} — {e['summary']}"
                        for e in reversed(await memory.episodes(case_id=case.id, limit=episode_window))]
    probe = " ".join([query, action.replace("_", " "), str(getattr(case, "scheme", "") or ""),
                      " ".join(f"{k} {v}" for k, v in ((case.facts or {}).items() if case is not None else []))])
    pack.knowledge = [f"[{f['namespace']}] {f['key']}: {json.dumps(f['value'], ensure_ascii=False)}"
                      for f in await memory.recall(probe, k=6)]
    pack.procedures = [f"{p['trigger']}: {json.dumps(p['steps'])} (worked {p['successes']}x)"
                       for p in await memory.procedures(action) if p["successes"] > p["failures"]][:3]
    return pack
