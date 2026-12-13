import { createClient } from "@supabase/supabase-js";

export function serverDb() {
  return createClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);
}

export async function currentMember() {
  const { data } = await serverDb().from("members").select("org_id, role").single();
  return data as { org_id: string; role: string } | null;
}
