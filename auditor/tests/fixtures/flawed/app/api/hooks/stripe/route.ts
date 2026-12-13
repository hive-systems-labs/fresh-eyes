import { adminDb } from "@/lib/db/admin";

export const POST = async (req: Request) => {
  // The header is read but never checked against the signing secret.
  const signature = req.headers.get("stripe-signature");
  const event = JSON.parse(await req.text());
  if (event.type === "payment_intent.succeeded") {
    await adminDb.from("ledger").insert({ org_id: event.data.object.metadata.org, amount: event.data.object.amount / 100 });
  }
  return Response.json({ ok: true, signed: Boolean(signature) });
};
