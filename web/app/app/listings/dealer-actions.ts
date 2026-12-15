"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";

import { requireUser } from "@/lib/auth";
import { consentText, type LeadResult, leadErrorText, normalizePhone, parseDealerCard, parseLeadResult } from "@/lib/dealer-contact";
import { DEALER_SERVICE_CODES, dealerServices } from "@/lib/dealer-services";
import { isIsoDate, type MyVisit, parseMyVisit, VISIT_SLOTS, visitConsentText, visitErrorText } from "@/lib/dealer-visits";
import { track } from "@/lib/events";
import { createClient } from "@/lib/supabase/server";

const ContactInput = z.object({
  name: z.string().trim().min(2, "Revisá tu nombre.").max(80, "Revisá tu nombre."),
  phone: z.string().trim().max(40),
  message: z.string().trim().max(500, "El mensaje es muy largo.").optional().default(""),
  consent: z.literal(true, { error: "Marcá la casilla para que le pasemos tus datos." }),
  notificationId: z.number().int().positive().nullable().optional().default(null),
  /** AG-01: codes of what the agency offers (the RPC checks them against the agency). */
  interests: z.array(z.enum(DEALER_SERVICE_CODES)).max(DEALER_SERVICE_CODES.length).optional().default([]),
});

export type ContactResult = { lead?: LeadResult; error?: string };

/**
 * «Quiero que me contacten» (spec §3.8): the buyer's own request, with the
 * consent they ticked. The RPC checks the channel, the listing, the consent
 * text and the daily cap, and logs dealer_lead_created without any of the
 * buyer's data. Nothing of what they typed goes to logs here either.
 */
export async function requestDealerContact(listingId: number, form: unknown): Promise<ContactResult> {
  const user = await requireUser();
  if (!Number.isInteger(listingId) || listingId <= 0) return { error: leadErrorText("contact_unavailable") };
  const parsed = ContactInput.safeParse(form);
  if (!parsed.success) return { error: parsed.error.issues[0]?.message ?? leadErrorText(null) };
  const v = parsed.data;
  const phone = normalizePhone(v.phone);
  if (!phone) return { error: leadErrorText("invalid_contact:phone") };
  const supabase = await createClient();
  // The consent names the agency the page showed: read again here, never taken from the browser.
  const { data: card } = await supabase.rpc("listing_dealer_card", { p_listing_id: listingId });
  const parsedCard = parseDealerCard(card);
  const dealerName = parsedCard?.dealerName;
  if (!dealerName) return { error: leadErrorText("contact_unavailable") };
  const { data, error } = await supabase.rpc("request_dealer_contact", {
    p_listing_id: listingId,
    p_name: v.name,
    p_phone: phone,
    p_message: v.message || null,
    p_consent: true,
    p_consent_text: consentText(dealerName),
    p_notification_id: v.notificationId,
    // Only when there are some: a database before 20270209120000 knows no p_interests.
    ...(v.interests.length ? { p_interests: dealerServices(v.interests) } : {}),
  });
  if (error) {
    // The code only (consent_required, rate_limited…), never the buyer's data.
    console.error("request_dealer_contact:", String(error.message ?? "").slice(0, 40));
    return { error: leadErrorText(error.message) };
  }
  const lead = parseLeadResult(data);
  if (!lead) return { error: leadErrorText(null) };
  if (lead.created) {
    // Ids only: never the name, phone or message (C2).
    await track(supabase, user.id, "dealer_contact_requested", {
      listing_id: listingId, dealer_id: parsedCard?.dealerId ?? undefined, origin: v.notificationId ? "alert" : "ficha",
      interests: v.interests.length,
    });
  }
  revalidatePath(`/app/listings/${listingId}`);
  return { lead };
}

const VisitInput = z.object({
  date: z.string().refine(isIsoDate, "Elegí un día de los próximos 14."),
  slot: z.enum(VISIT_SLOTS, { error: "Elegí mañana o tarde." }),
  name: z.string().trim().min(2, "Revisá tu nombre.").max(80, "Revisá tu nombre."),
  phone: z.string().trim().max(40),
  consent: z.literal(true, { error: "Marcá la casilla para que le pasemos tus datos." }),
  notificationId: z.number().int().positive().nullable().optional().default(null),
  interests: z.array(z.enum(DEALER_SERVICE_CODES)).max(DEALER_SERVICE_CODES.length).optional().default([]),
});

export type VisitResult = { visit?: MyVisit; created?: boolean; whatsapp?: string | null; error?: string };

function visitText(message: string | null | undefined): string {
  return visitErrorText(String(message ?? "").trim()) ?? leadErrorText(message);
}

/**
 * AG-02 «Quiero ir a verlo»: the buyer's own visit request, with the consent they ticked. The RPC
 * checks the switch, the listing, the day (tomorrow to 14 days ahead, a day the agency opens), the
 * consent text and the 24 h cap it shares with the contact. Nothing the buyer typed goes to logs.
 */
export async function requestDealerVisit(listingId: number, form: unknown): Promise<VisitResult> {
  const user = await requireUser();
  if (!Number.isInteger(listingId) || listingId <= 0) return { error: leadErrorText("contact_unavailable") };
  const parsed = VisitInput.safeParse(form);
  if (!parsed.success) return { error: parsed.error.issues[0]?.message ?? leadErrorText(null) };
  const v = parsed.data;
  const phone = normalizePhone(v.phone);
  if (!phone) return { error: leadErrorText("invalid_contact:phone") };
  const supabase = await createClient();
  // The consent names the agency the page showed: read again here, never taken from the browser.
  const { data: card } = await supabase.rpc("listing_dealer_card", { p_listing_id: listingId });
  const parsedCard = parseDealerCard(card);
  const dealerName = parsedCard?.dealerName;
  if (!dealerName) return { error: leadErrorText("contact_unavailable") };
  const { data, error } = await supabase.rpc("request_dealer_visit", {
    p_listing_id: listingId,
    p_date: v.date,
    p_slot: v.slot,
    p_name: v.name,
    p_phone: phone,
    p_consent: true,
    p_consent_text: visitConsentText(dealerName),
    p_notification_id: v.notificationId,
    p_interests: dealerServices(v.interests),
  });
  if (error) {
    console.error("request_dealer_visit:", String(error.message ?? "").slice(0, 40));
    return { error: visitText(error.message) };
  }
  const r = data && typeof data === "object" && !Array.isArray(data) ? (data as Record<string, unknown>) : {};
  const visit = parseMyVisit(r.visit);
  if (!visit) return { error: leadErrorText(null) };
  if (r.created === true) {
    // Ids, the slot and how far ahead only: never the name or the phone (C2).
    await track(supabase, user.id, "dealer_visit_form_sent", {
      listing_id: listingId, dealer_id: parsedCard?.dealerId ?? undefined, origin: v.notificationId ? "alert" : "ficha", slot: v.slot,
    });
  }
  revalidatePath(`/app/listings/${listingId}`);
  return { visit, created: r.created === true, whatsapp: typeof r.whatsapp === "string" && r.whatsapp ? r.whatsapp : null };
}

/** AG-02: the buyer takes the agency's proposal, or cancels their visit. Their own visit only (the RPC checks). */
export async function answerMyVisit(listingId: number, leadId: number, action: "accept" | "cancel"): Promise<VisitResult> {
  await requireUser();
  if (!Number.isInteger(listingId) || !Number.isInteger(leadId) || (action !== "accept" && action !== "cancel")) return { error: leadErrorText(null) };
  const supabase = await createClient();
  const { data, error } = action === "accept"
    ? await supabase.rpc("accept_my_dealer_visit", { p_lead_id: leadId })
    : await supabase.rpc("cancel_my_dealer_visit", { p_lead_id: leadId });
  if (error) {
    console.error(`${action}_my_dealer_visit:`, String(error.message ?? "").slice(0, 40));
    return { error: visitText(error.message) };
  }
  const visit = parseMyVisit(data);
  if (!visit) return { error: leadErrorText(null) };
  revalidatePath(`/app/listings/${listingId}`);
  return { visit };
}
