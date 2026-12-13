import { redirect } from "next/navigation";
import { getSessionContext } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import { createAdminClient } from "@/lib/supabase/admin";

interface Member {
  userId: string;
  email: string;
  role: string;
}

// Server component. The team list needs the admin client (emails live in
// auth.users), so it is loaded here on the server, only for the organisation
// of the signed-in user, and only owners get to see it.
async function loadTeam(orgId: string): Promise<Member[]> {
  const admin = createAdminClient();

  const { data: rows } = await admin
    .from("memberships")
    .select("user_id, role")
    .eq("org_id", orgId);

  const members: Member[] = [];
  for (const row of rows ?? []) {
    const { data } = await admin.auth.admin.getUserById(row.user_id);
    members.push({ userId: row.user_id, email: data.user?.email ?? "", role: row.role });
  }
  return members;
}

export default async function SettingsPage() {
  const session = await getSessionContext();
  if (!session) {
    redirect("/login");
  }

  const supabase = createClient();
  const { data: org } = await supabase
    .from("organisations")
    .select("id, name")
    .eq("id", session.orgId)
    .single();

  const members = session.role === "owner" ? await loadTeam(session.orgId) : [];

  return (
    <section>
      <h1>Settings</h1>

      <h2>Organisation</h2>
      <p>{org?.name ?? ""}</p>

      {session.role === "owner" ? (
        <>
          <h2>Team</h2>
          <ul>
            {members.map((member) => (
              <li key={member.userId}>
                {member.email} ({member.role})
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
