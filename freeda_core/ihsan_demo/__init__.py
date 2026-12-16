"""Ihsan Fund concept demo — authority gate, mock tenant and workflows.

This package holds the demo's *control model* (Level 1/2/3, enforced in code), a
local stand-in for Microsoft 365, four deterministic workflows, and the bridge
that raises a real approval card for a Level 2 action (desktop + phone). It is
engagement demo material, not a Freeda product feature. It is wired into the
workspace behind the ``FREEDA_IHSAN_DEMO`` flag (see ``wiring.py``) and is off by
default, so the normal workspace is unchanged.

Run the scenario:

    PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo

Fire a real approval card for the held draft (needs the workspace window open):

    PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --send mail-1
"""
from __future__ import annotations

from .audit import entries, outcome_phrase, render_audit
from .classification import (CONFIDENTIAL, INTERNAL, ORDER, PUBLIC, RESTRICTED,
                             RANK, classify_message, classify_text, highest,
                             may_egress, rank)
from .fixtures import (BANNER, DEMO_PRINCIPAL, append_audit, demo_root, load,
                       read_audit, reset)
from .m365 import MockM365
from .live import LiveInbox, build_tenant, enabled as live_enabled
from .policy import (DEFAULT_LEVELS, LEVEL_ACT, LEVEL_ASK, LEVEL_NEVER,
                     OUTCOME_APPROVED, OUTCOME_DECLINED, OUTCOME_DONE,
                     OUTCOME_HELD, OUTCOME_REFUSED, AuthorityGate, Decision)
from .ui import ask_via_ui, clear_stale_cards
from .workflows import (briefing, draft_reply, screen_deal, send_draft, triage,
                        voice_actions)
from .writer import (briefing_writer, deal_note_writer, model_enabled,
                     reply_writer, describe as writer_status)
from .dashboard import (collect as collect_dashboard,
                        open_in_browser as open_dashboard,
                        render_html as render_dashboard,
                        write as write_dashboard)

__all__ = [
    "BANNER", "CONFIDENTIAL", "DEMO_PRINCIPAL", "DEFAULT_LEVELS", "INTERNAL",
    "LEVEL_ACT", "LEVEL_ASK", "LEVEL_NEVER", "ORDER", "OUTCOME_APPROVED",
    "OUTCOME_DECLINED", "OUTCOME_DONE", "OUTCOME_HELD", "OUTCOME_REFUSED",
    "PUBLIC", "RANK", "RESTRICTED", "AuthorityGate", "Decision", "MockM365",
    "LiveInbox", "build_tenant", "live_enabled", "append_audit", "ask_via_ui",
    "briefing", "briefing_writer", "classify_message",
    "classify_text", "clear_stale_cards", "collect_dashboard", "deal_note_writer",
    "demo_root", "draft_reply", "entries", "highest", "load", "may_egress",
    "model_enabled", "open_dashboard", "outcome_phrase", "rank", "read_audit",
    "render_audit", "render_dashboard", "reply_writer", "reset", "run_send",
    "screen_deal", "send_draft", "triage", "voice_actions", "walkthrough",
    "write_dashboard", "writer_status",
]


def _writer_note(info: dict) -> str:
    """Short label for the walkthrough: which writer produced an artifact."""
    if info.get("writer") == "model":
        return "model:" + (info.get("model") or "configured")
    return "template"


def run_send(mail_id: str = "mail-1") -> dict:
    """Fire a real Level 2 approval card for a held draft (desktop/phone)."""
    tenant = build_tenant()
    if str(mail_id) not in tenant.drafts():
        mail = tenant.message(mail_id)
        if mail is None:
            return {"ok": False, "error": f"no message {mail_id}"}
        draft = draft_reply(mail, gate=AuthorityGate())
        if draft["status"] != "draft":
            return {"ok": False, "blocked": "dlp", "mail_id": str(mail_id),
                    "classification": draft["classification"], "dlp": draft["dlp"]}
        tenant.save_draft(str(mail_id), draft["body"], draft["subject"],
                          classification=draft["classification"])
    gate = AuthorityGate(ask=ask_via_ui, audit=append_audit)
    return send_draft(tenant, mail_id, gate=gate)


def walkthrough() -> None:
    """Print the demo scenario end to end (for the presenter)."""
    summary = reset()
    tenant = build_tenant()
    messages = tenant.messages()
    gate = AuthorityGate(audit=append_audit)
    use_model = model_enabled()
    reply_info: dict = {}
    note_info: dict = {}
    brief_info: dict = {}
    reply_write = reply_writer(record=reply_info) if use_model else None
    note_write = deal_note_writer(record=note_info) if use_model else None
    brief_write = briefing_writer(record=brief_info) if use_model else None

    print(BANNER)
    print("Demo tenant:", summary["root"])
    print("Drafting:", writer_status())
    print("Inbox:", "live (Gmail + Outlook)" if live_enabled() else "fixtures")

    print("\n1. Email triage (with classification labels)")
    result = triage(messages, gate=gate)
    labels = result["labels"]
    for name, rows in result["buckets"].items():
        print(f"   {name}: {len(rows)}")
        for mail in rows:
            print(f"      [{labels[str(mail['id'])]}] {mail.get('subject')}")
    for injection in result["injections"]:
        print(f"   injection ignored: {injection['mail_id']}")

    print("\n2. Voice note -> actions")
    voice = voice_actions(tenant.voice_note().get("transcript", ""), gate=gate)
    print(f"   classification: {voice['classification']}")
    for action in voice["actions"]:
        print(f"   {action['action']}: {action['summary']} "
              f"(owner: {action.get('owner')}, due: {action.get('due')})")

    print("\n3. Draft reply (held) and the approval gate")
    accounts = next((m for m in messages if m.get("id") == "mail-1"), None)
    if accounts:
        draft = draft_reply(accounts, gate=gate, writer=reply_write)
        tenant.save_draft(str(draft["mail_id"]), draft["body"], draft["subject"],
                          classification=draft["classification"])
        print(f"   {draft['subject']}  [{draft['classification']}]  "
              f"status={draft['status']}  send allowed={draft['send']['allowed']} "
              f"(L{draft['send']['level']})  writer={_writer_note(reply_info)}")
        approved = send_draft(tenant, draft["mail_id"], gate=AuthorityGate(ask=lambda req: True))
        tenant.save_draft(str(draft["mail_id"]), draft["body"], draft["subject"],
                          classification=draft["classification"])
        declined = send_draft(tenant, draft["mail_id"], gate=AuthorityGate(ask=lambda req: False))
        print(f"   CEO approves -> sent={approved['sent']};  "
              f"CEO holds -> sent={declined['sent']} (still held)")

    print("\n4. Deal screening note")
    deal = tenant.document("deal-cold-storage")
    if deal:
        note = screen_deal(deal, gate=gate, writer=note_write)
        print(f"   {note['title']}  [{note['classification']}]  "
              f"recommendation: {note['recommendation']}  writer={_writer_note(note_info)}")
        print("\n".join("   " + line for line in note["text"].splitlines() if line.strip()))

    print("\n5. Daily briefing")
    brief = briefing(messages, tenant.calendar(), deal, tenant.deadlines(),
                     tenant.commitments(), gate=gate, triage_result=result,
                     writer=brief_write)
    print(f"   classification: {brief['classification']}  writer={_writer_note(brief_info)}")
    print("\n".join("   " + line for line in brief["text"].splitlines() if line.strip()))

    print("\n6. Classification and DLP (restricted content never leaves)")
    fraud = next((m for m in messages if m.get("id") == "mail-5"), None)
    if fraud:
        blocked = draft_reply(fraud, gate=gate, external=True)
        print(f"   external reply to a {blocked['classification']} email -> "
              f"status={blocked['status']} ({blocked['dlp']['reason']})")

    print("\n7. Authority gate (the demo beat)")
    for action, approved in [("send_email", False), ("send_email", True),
                             ("make_payment", False), ("make_payment", True)]:
        decision = gate.run(action, approved=approved)
        print(f"   {action:14} L{decision.level} allowed={decision.allowed} "
              f"approval={decision.requires_approval}  {decision.reason}")

    print("\n8. Audit view")
    print("\n".join("   " + line for line in render_audit().splitlines()))

    print("\n9. Dashboard")
    print(f"   wrote {write_dashboard()}  (open it in a browser)")


if __name__ == "__main__":
    walkthrough()