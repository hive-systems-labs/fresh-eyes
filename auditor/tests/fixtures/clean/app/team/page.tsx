// A server component may use the admin client: nothing here reaches the browser.
import { adminDb } from "@/lib/db/admin";
import { currentMember } from "@/lib/db/server";

export default async function TeamPage() {
  const member = await currentMember();
  const { data } = await adminDb.from("members").select("user_id, role").eq("org_id", member?.org_id);
  return <pre>{JSON.stringify(data)}</pre>;
}
