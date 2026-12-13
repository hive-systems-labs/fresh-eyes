import { adminDb } from "@/lib/db/admin";

export async function GET(_req: Request, { params }: { params: { id: string } }) {
  const { data } = await adminDb.from("notes").select("*").eq("id", params.id).single();
  return Response.json(data);
}
