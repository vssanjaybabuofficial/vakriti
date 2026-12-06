"""Build and bind every service (prototype + 2.0) onto `app.core.core`. Used by app.main's lifespan and by tests.

Nothing here contacts a cloud service at construction time: Gemini, Firebase, the portal and WhatsApp are only
called when a request needs them, and each has an offline/simulated path for local runs."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from app.core import core

log = logging.getLogger(__name__)


async def build_services(settings: Any, repo: Any, *, vault: Any = None, portal_transport: Any = None,
                         agent_factory: Callable[[Any], Any] | None = None, seed_memory: bool = True,
                         worker_mode: str | None = None) -> Any:
    from app.abuse.claim_checks import ClaimChecks
    from app.agents import adk_app
    from app.agents.portal import CmchisPortalAgent
    from app.agents.portal_sync import PortalSync
    from app.agents.supervisor import Supervisor
    from app.agents.tracking import Tracker
    from app.api.hitl_notify import on_escalation
    from app.assistant.agent import Assistant
    from app.assistant.cases import CaseService
    from app.assistant.conversations import ConversationService
    from app.assistant.drafts import DraftService
    from app.assistant.i18n import t
    from app.assistant.tools import ToolRouter
    from app.auth.limits import Usage
    from app.auth.users import UserService
    from app.channels.whatsapp import WhatsApp
    from app.docs.service import DocumentService
    from app.docs.vault import Vault
    from app.guardian.guardian import Guardian
    from app.harness import loop as harness
    from app.hitl import DbHitlStore, HitlKind, hitl
    from app.memory.seed import seed_semantic
    from app.memory.store import MemoryStore
    from app.notify import Notifier
    from app.portal_client.client import PortalClient
    from app.portal_client.crypto import token_cipher
    from app.portal_client.links import PortalLinkService
    from app.rules.registry import registry
    from app.security.secrets import secrets
    from app.worker import Worker

    s = settings
    core.repo = repo
    core.memory = MemoryStore(repo)
    if seed_memory:
        log.info("semantic memory seeded with %d facts", await seed_semantic(core.memory))
    harness.bind(repo, core.memory, s.harness_backoff_seconds)
    adk_app.bind_repo(repo, core.memory)

    # ---- registry (YAML -> scheme_versions -> active versions)
    registry.bind(repo, s.public_scheme_codes())
    await registry.seed()
    await registry.load()
    core.registry = registry

    # ---- HITL (durable) + Guardian (persisted proposals, restart sweeper)
    hitl.store = DbHitlStore(repo)
    hitl.on(HitlKind.ESCALATION, on_escalation)
    restored = await hitl.restore()
    core.hitl = hitl
    core.guardian = Guardian(repo, s.undo_window_seconds)

    # ---- prototype services
    core.vault = vault or Vault()
    core.whatsapp = WhatsApp()
    portal = CmchisPortalAgent(s.portal_base_url, core.vault, memory=core.memory)
    core.tracker = Tracker(repo, portal, hitl, s, core.whatsapp, memory=core.memory)
    core.supervisor = Supervisor(repo, core.guardian, hitl, core.vault, s, portal, core.tracker, memory=core.memory)

    # ---- 2.0 services
    core.users = UserService(repo, s.block_cache_seconds)
    core.usage = Usage(repo)
    core.notifier = Notifier(repo, core.whatsapp, s)
    core.checks = ClaimChecks(repo, s, registry, core.notifier, hitl)
    core.documents = DocumentService(repo, core.vault, s, core.checks)
    core.cases = CaseService(repo, registry, s, core.checks, core.documents)
    core.cases.memory = core.memory
    core.worker = Worker(repo, s, worker_mode)
    core.worker.before_job = registry.load  # pinned scheme versions published by another instance
    portal_client = PortalClient(s.portal_base_url, s.portal_client_id, secrets().get("portal_client_secret"),
                                 transport=portal_transport)
    core.portal_links = PortalLinkService(repo, portal_client, token_cipher(), s)
    core.drafts = DraftService(repo, core.guardian, core.cases, core.worker, core.portal_links, s,
                               checks=core.checks, notifier=core.notifier, hitl=hitl, supervisor=core.supervisor,
                               agent_factory=agent_factory)
    core.router = ToolRouter(core.supervisor, core.cases, core.drafts, core.checks, registry, core.guardian)
    core.conversations = ConversationService(repo)
    core.assistant = Assistant(core.router, core.cases, core.conversations, registry, s)
    core.portal_sync = PortalSync(repo, core.portal_links, core.notifier, registry, s, core.vault)

    # ---- layer-3 abuse signals (M12/M17) and WhatsApp chat-export imports (M11)
    from app.abuse.signals import AbuseSignals
    from app.imports.whatsapp_export import WhatsappImportService

    core.abuse = AbuseSignals(repo, s)
    core.imports = WhatsappImportService(repo, s, core.vault, registry, core.cases, core.documents,
                                         llm_available=core.assistant.llm_available)
    core.worker.register("wa_import", core.imports.run_job)

    # ---- policies (M12): upload -> extract/draft job -> golden tests -> publish
    from app.policies.service import PolicyService

    core.policies = PolicyService(repo, s, core.vault, registry, llm_available=core.assistant.llm_available)
    core.worker.register("policy_extract", core.policies.run_job)

    async def draft_saved_message(case_id: str, card: dict[str, Any]) -> None:
        """Tell every conversation on the case that the draft is saved (the job runs after the chat turn)."""
        case = await repo.get_case(case_id)
        lang = case.language if case is not None and case.language in {"en", "ta", "hi"} else "en"
        for conv in await core.conversations.for_case(case_id):
            await core.conversations.add(conv.id, "assistant", t("draft_saved", lang, ref=card["data"]["draft_ref"]),
                                         cards=[card])
            state = dict(conv.state or {})
            state.update(stage="saved", proposal_id=None)
            await core.conversations.update(conv.id, state=state)

    core.drafts.on_saved.append(draft_saved_message)

    swept = await core.guardian.sweep()  # proposals whose undo window ended while the process was down
    if restored or swept:
        log.info("restored %d checkpoint(s), swept %d proposal(s)", restored, swept)
    return core
