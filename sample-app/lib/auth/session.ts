import { createClient } from "@/lib/supabase/server";

export type Role = "owner" | "staff";

export interface SessionContext {
  userId: string;
  email: string | null;
  orgId: string;
  role: Role;
}

/**
 * Returns the signed-in user with their organisation and role, or null when
 * there is no valid session. The user is verified with the auth server
 * (getUser), not read from the cookie alone.
 */
export async function getSessionContext(): Promise<SessionContext | null> {
  const supabase = createClient();

  const {
    data: { user },
    error,
  } = await supabase.auth.getUser();

  if (error || !user) {
    return null;
  }

  const { data: membership } = await supabase
    .from("memberships")
    .select("org_id, role")
    .eq("user_id", user.id)
    .limit(1)
    .maybeSingle();

  if (!membership) {
    return null;
  }

  return {
    userId: user.id,
    email: user.email ?? null,
    orgId: membership.org_id,
    role: membership.role as Role,
  };
}
