import { NextResponse } from "next/server";
import type Stripe from "stripe";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

// Stripe calls this endpoint when a customer completes Checkout for an invoice.
export async function POST(request: Request) {
  let event: Stripe.Event;

  try {
    event = (await request.json()) as Stripe.Event;
  } catch {
    return NextResponse.json({ error: "Invalid payload" }, { status: 400 });
  }

  if (!event?.id || !event?.type) {
    return NextResponse.json({ error: "Invalid payload" }, { status: 400 });
  }

  if (event.type === "checkout.session.completed") {
    const session = event.data.object as Stripe.Checkout.Session;
    const invoiceId = session.metadata?.invoice_id;

    if (!invoiceId || typeof session.amount_total !== "number") {
      return NextResponse.json({ error: "Missing invoice reference" }, { status: 400 });
    }

    const admin = createAdminClient();

    const { data: invoice } = await admin
      .from("invoices")
      .select("id, org_id")
      .eq("id", invoiceId)
      .maybeSingle();

    if (!invoice) {
      return NextResponse.json({ error: "Invoice not found" }, { status: 404 });
    }

    await admin.from("payments").insert({
      org_id: invoice.org_id,
      invoice_id: invoice.id,
      amount_cents: session.amount_total,
      stripe_event_id: event.id,
      stripe_payment_intent:
        typeof session.payment_intent === "string" ? session.payment_intent : null,
    });

    await admin
      .from("invoices")
      .update({ status: "paid", paid_at: new Date().toISOString() })
      .eq("id", invoice.id);
  }

  return NextResponse.json({ received: true });
}
