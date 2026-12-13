import { serverDb } from "@/lib/db/server";

export async function POST(req: Request) {
  const { userId, isAdmin } = await req.json();
  if (!isAdmin) {
    return new Response("Forbidden", { status: 403 });
  }
  await serverDb().from("members").update({ role: "owner" }).eq("user_id", userId);
  return Response.json({ ok: true });
}
