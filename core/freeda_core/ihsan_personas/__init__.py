"""Offline all-phase Ihsan persona prototype.

This package is deterministic and local-only. It implements the persona runtime,
skill engine, authority/audit/register controls and representative workflows for
phases 0–9 using the controlled inventory in ``docs/ihsan/controlbook``. It is
not wired into Freeda's live runtime, performs no network access and does not
claim production Microsoft 365, Excel or ERP integration.
"""
from __future__ import annotations

from .audit import AuditJournal
from .authority import Approval, AuthorityDecision, AuthorityService
from .controlbook import Controlbook
from .integrations import MockIntegrationPlane
from .personas import PersonaActivation, PersonaRuntime
from .registers import RegisterStore
from .runner import PrototypeContext, run_all, run_phase
from .skills import SkillEngine

__all__ = [
    "Approval", "AuditJournal", "AuthorityDecision", "AuthorityService",
    "Controlbook", "MockIntegrationPlane", "PersonaActivation", "PersonaRuntime",
    "PrototypeContext", "RegisterStore", "SkillEngine", "run_all", "run_phase",
]
