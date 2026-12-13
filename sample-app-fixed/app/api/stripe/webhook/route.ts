import { NextResponse } from "next/server";
import type Stripe from "stripe";
import { stripe } from "@/lib/stripe";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

// Stripe calls this endpoint when a customer completes Checkout for an invoice.
export async function POST(request: Request) {
  const secret = process.env.STRIPE_WEBHOOK_SECRET;
  if (!secret) {
    console.error("stripe webhook: STRIPE_WEBHOOK_SECRET is not set");
    return NextResponse.json({ error: "Webhook is not configured" }, { status: 500 });
  }

  // The signature covers the exact bytes Stripe sent, so read the raw text and
  // let the SDK verify it before anything is parsed. constructEvent checks the
  // HMAC-SHA256 in the Stripe-Signature header and rejects timestamps older
  // than its default tolerance of 300 seconds.
  const rawBody = await request.text();
  const signatureHeader = request.headers.get("stripe-signature");

  if (!signatureHeader) {
    return NextResponse.json({ error: "Invalid signature" }, { status: 400 });
  }

  let event: Stripe.Event;
  try {
    event = stripe.webhooks.constructEvent(rawBody, signatureHeader, secret);
  } catch {
    return NextResponse.json({ error: "Invalid signature" }, { status: 400 });
  }

  // checkout.session.completed only means the customer finished Checkout. With
  // delayed methods such as SEPA debit the money arrives later, the session is
  // still "unpaid" here, and checkout.session.async_payment_succeeded follows
  // when it clears. A payment is recorded only when the session says "paid".
  if (
    event.type !== "checkout.session.completed" &&
    event.type !== "checkout.session.async_payment_succeeded"
  ) {
    return NextResponse.json({ received: true });
  }

  const session = event.data.object as Stripe.Checkout.Session;

  if (session.payment_status !== "paid") {
    return NextResponse.json({ received: true });
  }

  const invoiceId = session.metadata?.invoice_id;
  if (!invoiceId || typeof session.amount_total !== "number") {
    return NextResponse.json({ error: "Missing invoice reference" }, { status: 400 });
  }

  const admin = createAdminClient();

  // Idempotent: record_payment stores the event id in stripe_events and writes
  // the payment and the invoice status in the same transaction. A second
  // delivery of the same event id returns "duplicate" and changes nothing.
  // The function also refuses an amount that differs from the invoice total.
  const { data: outcome, error } = await admin.rpc("record_payment", {
    p_event_id: event.id,
    p_event_type: event.type,
    p_invoice_id: invoiceId,
    p_amount_cents: session.amount_total,
    p_payment_intent: typeof session.payment_intent === "string" ? session.payment_intent : null,
  });

  if (error) {
    // A 5xx makes Stripe retry later; nothing was written.
    console.error("stripe webhook: record_payment failed", error.message);
    return NextResponse.json({ error: "Could not record the payment" }, { status: 500 });
  }

  if (outcome === "invoice_not_found") {
    return NextResponse.json({ error: "Invoice not found" }, { status: 404 });
  }

  if (outcome === "amount_mismatch") {
    // Nothing was written. The failed delivery stays visible in the Stripe
    // dashboard so that a person looks at it.
    console.error("stripe webhook: amount does not match invoice", invoiceId, event.id);
    return NextResponse.json({ error: "Amount does not match the invoice" }, { status: 400 });
  }

  if (outcome === "duplicate") {
    return NextResponse.json({ received: true, duplicate: true });
  }

  return NextResponse.json({ received: true });
}
