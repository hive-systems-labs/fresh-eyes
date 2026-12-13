import { adminDb } from "@/lib/db/admin";
import { sendDigest } from "@/lib/mail";

export async function GET() {
  const { data } = await adminDb.from("contacts").select("id, email");
  await Promise.all((data ?? []).map(async (contact) => {
    await sendDigest(contact.email);
  }));
  return Response.json({ ok: true });
}
