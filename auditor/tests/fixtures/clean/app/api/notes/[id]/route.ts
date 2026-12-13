import { adminDb } from "@/lib/db/admin";
import { currentMember } from "@/lib/db/server";

export async function GET(_req: Request, { params }: { params: { id: string } }) {
  const member = await currentMember();
  if (!member) {
    return new Response("Unauthorized", { status: 401 });
  }
  const { data } = await adminDb.from("notes").select("*").eq("id", params.id).eq("org_id", member.org_id).maybeSingle();
  return data ? Response.json(data) : new Response("Not found", { status: 404 });
}
