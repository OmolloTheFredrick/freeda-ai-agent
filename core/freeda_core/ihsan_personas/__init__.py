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
from .graph_access import SharePointAccessPrototype
from .harness import run_acceptance_harness
from .integrations import MockIntegrationPlane
from .models import DeterministicPersonaModel, PersonaModel, run_second_model_harness
from .personas import PersonaActivation, PersonaRuntime
from .registers import RegisterStore
from .runner import PrototypeContext, run_all, run_phase
from .skills import SkillEngine

__all__ = [
    "Approval", "AuditJournal", "AuthorityDecision", "AuthorityService",
    "Controlbook", "MockIntegrationPlane", "PersonaActivation", "PersonaRuntime",
    "SharePointAccessPrototype",
    "PrototypeContext", "RegisterStore", "SkillEngine", "DeterministicPersonaModel",
    "PersonaModel", "run_acceptance_harness", "run_all", "run_phase", "run_second_model_harness",
]
