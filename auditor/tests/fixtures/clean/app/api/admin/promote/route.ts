import { currentMember, serverDb } from "@/lib/db/server";

export async function POST(req: Request) {
  // "role" in the body is the role to give to someone else: data, not the caller's permission.
  const { userId, role } = await req.json();
  const member = await currentMember();
  if (member?.role !== "owner") {
    return new Response("Forbidden", { status: 403 });
  }
  await serverDb().from("members").update({ role: role }).eq("user_id", userId).eq("org_id", member.org_id);
  return Response.json({ ok: true });
}
