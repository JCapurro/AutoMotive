"""Agencias AG-02 (docs/BACKLOG_AGENCIAS.md, migration 20270210120000_dealer_visits): tell the
buyer how the agency answered their visit request.

When the agency confirms the day («Confirmar») or proposes another («Proponer otro horario»),
dealer_answer_visit() sets visit_answered_at and clears buyer_notified_at; this sends one email to
the buyer's account email, through the existing email channel, with a link to the listing page
(where they take the proposal or cancel), and marks buyer_notified_at so it goes once. A buyer who
took the proposal or cancelled needs no email (the RPCs mark it). Logs carry lead and dealer ids
only: never the buyer's email, name or phone.
"""
from __future__ import annotations

import logging
from html import escape
from typing import Any, Mapping

from config import WEB_BASE_URL
from db.repos import dealers as repo
from notifications.dealer_leads import when_text
from notifications.links import Links
from notifications.templates import EmailMessage, vehicle

log = logging.getLogger("dealer_visits")

CONFIRMED_SUBJECT = "{dealer} te espera {when}"
CONFIRMED_BODY = "Confirmó tu visita para ver el {car}."
PROPOSED_SUBJECT = "{dealer} te propone ir {when}"
PROPOSED_BODY = "Para ver el {car} te propone otro horario: {when}. Habías pedido {asked}."
PROPOSED_ASK = "Si te queda bien, aceptalo desde la ficha del auto. Si no, podés cancelar y pedir otro día."
PLACE = "Dirección: {place}."
CTA_CONFIRMED = "Ver el auto"
CTA_PROPOSED = "Responder"
FOOTER = "Recibís este email porque pediste ir a ver este auto en Ese Auto."


def listing_url(listing_id: Any, links: Links | None) -> str:
    base = (links.base_url if links is not None and links.base_url else WEB_BASE_URL).rstrip("/")
    return f"{base}/app/listings/{listing_id}" if listing_id else f"{base}/app"


def place(row: Mapping[str, Any]) -> str | None:
    parts = [str(p).strip() for p in (row.get("address_text"), row.get("locality_label")) if p and str(p).strip()]
    return ", ".join(parts) or None


def message(row: Mapping[str, Any], links: Links | None) -> EmailMessage:
    """The email for one answered visit: confirmed, or a proposal to take or cancel."""
    dealer = str(row.get("dealer_name") or "La agencia").strip()
    car = vehicle(dict(row))
    proposed = row.get("visit_status") == "propuesta" and row.get("proposed_date")
    if proposed:
        when = when_text(row.get("proposed_date"), row.get("proposed_slot"))
        subject = PROPOSED_SUBJECT.format(dealer=dealer, when=when)
        paragraphs = [PROPOSED_BODY.format(car=car, when=when, asked=when_text(row.get("visit_date"), row.get("visit_slot"))),
                      PROPOSED_ASK]
        cta = CTA_PROPOSED
    else:
        when = when_text(row.get("visit_date"), row.get("visit_slot"))
        subject = CONFIRMED_SUBJECT.format(dealer=dealer, when=when)
        paragraphs = [CONFIRMED_BODY.format(car=car)]
        cta = CTA_CONFIRMED
    if where := place(row):
        paragraphs.append(PLACE.format(place=where))
    url = listing_url(row.get("listing_id"), links)
    text = "\n".join([subject, "", *paragraphs, "", f"{cta}: {url}", "", "—", FOOTER])
    html = ('<div style="font-family:Arial,Helvetica,sans-serif;max-width:580px;margin:auto;color:#14213d;padding:28px">'
            '<p style="font-size:12px;color:#4e5a73">ESE AUTO · TU VISITA</p>'
            f'<h1 style="font-size:22px">{escape(subject)}</h1>'
            + "".join(f'<p style="font-size:15px;line-height:1.6;margin:0 0 8px">{escape(p)}</p>' for p in paragraphs) +
            f'<p><a href="{escape(url, quote=True)}" style="display:inline-block;background:#14213d;color:#ffffff;'
            f'padding:12px 20px;border-radius:6px;text-decoration:none">{escape(cta)}</a></p>'
            f'<p style="font-size:12px;color:#4e5a73">{escape(FOOTER)}</p></div>')
    return EmailMessage(subject, text, html)


async def notify_visit_answers(channel, links: Links | None, *, limit: int = 50) -> int:
    """Email each buyer whose visit the agency answered since they were last told; mark it. Returns
    how many emails went out. A failed send stays queued for the next tick."""
    if channel is None or not await repo.visits_ready():
        return 0
    sent = 0
    for row in await repo.visits_to_tell_buyers(limit):
        lead_id = row["lead_id"]
        when = row.get("proposed_date") if row.get("visit_status") == "propuesta" else row.get("visit_date")
        slot = row.get("proposed_slot") if row.get("visit_status") == "propuesta" else row.get("visit_slot")
        key = f"dealer-visit-{lead_id}-{row.get('visit_status')}-{when}-{slot}"
        result = await channel.send_message(row["email"], message(row, links), idempotency_key=key, unsubscribe_token=None)
        if result.ok:
            await repo.mark_visit_buyer_notified([lead_id])
            sent += 1
            log.info("dealer %s: buyer told about visit %s (%s)", row.get("dealer_id"), lead_id, row.get("visit_status"))
        else:
            log.warning("dealer %s: visit email failed (%s), lead %s", row.get("dealer_id"), result.error, lead_id)
    return sent
