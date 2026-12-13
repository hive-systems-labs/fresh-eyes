import { NextResponse } from "next/server";
import { z } from "zod";
import { getSessionContext } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import { stripe } from "@/lib/stripe";

// Unknown keys are dropped by zod, so a "role" sent by the client never reaches the handler.
const bodySchema = z.object({
  invoice_id: z.string().min(1),
  amount: z.number().int().positive(),
});

// Issues a full or partial refund for a paid invoice. Owners only.
export async function POST(request: Request) {
  const session = await getSessionContext();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  let json: unknown;
  try {
    json = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON" }, { status: 400 });
  }

  const parsed = bodySchema.safeParse(json);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid request" }, { status: 400 });
  }
  const body = parsed.data;

  const supabase = createClient();

  const { data: invoice } = await supabase
    .from("invoices")
    .select("id, org_id, status, total_cents")
    .eq("id", body.invoice_id)
    .eq("org_id", session.orgId)
    .maybeSingle();

  if (!invoice || invoice.org_id !== session.orgId) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  // The role comes from the caller's membership, looked up on the server.
  if (session.role !== "owner") {
    return NextResponse.json({ error: "Only owners can issue refunds" }, { status: 403 });
  }

  if (invoice.status !== "paid") {
    return NextResponse.json({ error: "Only paid invoices can be refunded" }, { status: 409 });
  }
  if (body.amount > invoice.total_cents) {
    return NextResponse.json({ error: "Refund exceeds the invoice total" }, { status: 400 });
  }

  const { data: payment } = await supabase
    .from("payments")
    .select("stripe_payment_intent")
    .eq("invoice_id", invoice.id)
    .order("created_at", { ascending: false })
    .limit(1)
    .maybeSingle();

  if (!payment?.stripe_payment_intent) {
    return NextResponse.json({ error: "No card payment found" }, { status: 409 });
  }

  const refund = await stripe.refunds.create({
    payment_intent: payment.stripe_payment_intent,
    amount: body.amount,
  });

  const { data: row, error } = await supabase
    .from("refunds")
    .insert({
      org_id: session.orgId,
      invoice_id: invoice.id,
      amount_cents: body.amount,
      stripe_refund_id: refund.id,
      created_by: session.userId,
    })
    .select("id")
    .single();

  if (error || !row) {
    return NextResponse.json({ error: "Refund issued but not recorded" }, { status: 500 });
  }

  return NextResponse.json({ refund_id: row.id, invoice_id: invoice.id, amount: body.amount });
}
