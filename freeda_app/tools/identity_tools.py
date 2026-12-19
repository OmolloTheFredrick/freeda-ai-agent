"""Compatibility shim — working memory moved to :mod:`freeda_core.working`.

M0 of the memory-tiers plan moved working memory out of this module into
``freeda_core/working.py`` (logic) and ``working_tools.py`` (tools). The contact
helpers now live in :mod:`freeda_core.memory_files`. This module remains only so
older importers keep resolving; new code should import from those modules.
"""
from __future__ import annotations

# Contact parser re-exports (now in freeda_core.memory_files).
from freeda_core.memory_files import (  # noqa: F401
    parse_contacts as _parse_contacts,
    match_contacts as _match_contacts,
    format_fields as _format_fields,
    _as_text,
    _contact_email,
    _normalise,
)

# Working memory now lives in freeda_core.working / working_tools.
from freeda_core.working import begin_session, set_session, session  # noqa: F401
from freeda_app.tools.working_tools import (  # noqa: F401
    WorkingAddTool,
    WorkingGetTool,
    WorkingUpdateTool,
    WorkingDoneTool,
    WorkingClearTool,
    ContextPinTool,
    ContextStatusTool,
    WorkingMemoryAddTool,
    WorkingMemoryGetTool,
    WorkingMemoryClearTool,
)
