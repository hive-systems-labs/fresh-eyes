import Stripe from "stripe";
import { adminDb } from "@/lib/db/admin";

const stripe = new Stripe(process.env.STRIPE_SECRET_KEY!);

export const POST = async (req: Request) => {
  let event: Stripe.Event;
  try {
    event = stripe.webhooks.constructEvent(
      await req.text(),
      req.headers.get("stripe-signature") ?? "",
      process.env.STRIPE_WEBHOOK_SECRET!,
    );
  } catch {
    return new Response("Bad signature", { status: 400 });
  }
  if (event.type === "payment_intent.succeeded") {
    const intent = event.data.object;
    await adminDb
      .from("ledger")
      .upsert({ event_id: event.id, org_id: intent.metadata.org, amount_cents: intent.amount }, { onConflict: "event_id", ignoreDuplicates: true });
  }
  return Response.json({ ok: true });
};
