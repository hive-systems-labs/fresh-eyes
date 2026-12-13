import { adminDb } from "@/lib/db/admin";
import { sendDigest } from "@/lib/mail";

export const maxDuration = 30;

export async function GET(req: Request) {
  if (req.headers.get("authorization") !== `Bearer ${process.env.CRON_SECRET}`) {
    return new Response("Unauthorized", { status: 401 });
  }
  const { data } = await adminDb.from("contacts").select("id, email").limit(100);
  for (const contact of data ?? []) {
    await sendDigest(contact.email);
  }
  return Response.json({ ok: true });
}
