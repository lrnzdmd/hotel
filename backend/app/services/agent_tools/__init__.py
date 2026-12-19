"""Copilot agent tool registry.

Read tools run immediately; `propose_*` tools only create Human-in-the-Loop cards.
Each tool declares a minimum role: the model is only shown (and may only call) the tools
the current user is allowed to use.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import PropertyContext
from app.models.enums import Role, has_min_role
from app.services.agent_tools.action_tools import ACTION_TOOLS
from app.services.agent_tools.common import (
    ToolContext,
    ToolExecutionState,
    ToolResult,
    ToolSpec,
    fail,
    format_untrusted_hits_for_llm,
)
from app.services.agent_tools.read_tools import READ_TOOLS
from app.services.embeddings import EmbeddingClient
from app.services.pms import PMSAdapter, PMSError

logger = logging.getLogger(__name__)

ALL_TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in (*READ_TOOLS, *ACTION_TOOLS)}


def tools_for_role(role: Role) -> list[dict[str, Any]]:
    return [spec.definition() for spec in ALL_TOOLS.values() if has_min_role(role, spec.min_role)]


def _readable_validation_error(exc: ValidationError) -> str:
    problems = []
    for err in exc.errors()[:4]:
        where = ".".join(str(p) for p in err.get("loc", ())) or "argomenti"
        problems.append(f"{where}: {err.get('msg', 'valore non valido')}")
    return "Argomenti non validi — " + "; ".join(problems)


async def execute_tool_call(
    *,
    name: str,
    arguments: dict[str, Any],
    ctx: PropertyContext,
    db: AsyncSession,
    embedder: EmbeddingClient,
    pms: PMSAdapter,
    state: ToolExecutionState,
) -> ToolResult:
    """Validate and execute one allowlisted tool scoped to `ctx.property_id` and `ctx.role`."""
    spec = ALL_TOOLS.get(name)
    if spec is None:
        return fail(f"Strumento sconosciuto '{name}'.")
    if not has_min_role(ctx.role, spec.min_role):
        return fail("Questa informazione è riservata a un ruolo superiore al tuo.")
    # Argument names only: values may contain guest personal data.
    logger.info("Copilot tool call %s(%s)", name, ", ".join(sorted(arguments or {})))
    try:
        args = spec.args_model.model_validate(arguments or {})
    except ValidationError as exc:
        return fail(_readable_validation_error(exc))
    if spec.uses_pms:
        state.used_pms_tools = True
    tc = ToolContext(ctx=ctx, db=db, embedder=embedder, pms=pms, state=state)
    try:
        return await spec.handler(args, tc)
    except PMSError as exc:
        return fail(str(exc))
    except Exception:
        # Never break the chat stream: the model gets a neutral error and can tell the user.
        logger.exception("Copilot tool %s failed", name)
        return fail("Errore interno durante la lettura dei dati: riprova o usa la schermata PMS.")


__all__ = [
    "ALL_TOOLS",
    "ToolExecutionState",
    "execute_tool_call",
    "format_untrusted_hits_for_llm",
    "tools_for_role",
]
