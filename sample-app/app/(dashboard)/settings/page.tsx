"use client";

import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";
import { createAdminClient } from "@/lib/supabase/admin";

interface Member {
  userId: string;
  email: string;
  role: string;
}

export default function SettingsPage() {
  const [members, setMembers] = useState<Member[]>([]);
  const [orgName, setOrgName] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      const supabase = createClient();

      const { data: org } = await supabase.from("organisations").select("id, name").single();
      if (!org) {
        setLoading(false);
        return;
      }
      setOrgName(org.name);

      // Memberships only expose the current user's own row, and emails live in
      // auth.users, so the team list is loaded with the admin client.
      const admin = createAdminClient();

      const { data: rows } = await admin
        .from("memberships")
        .select("user_id, role")
        .eq("org_id", org.id);

      const { data: userList } = await admin.auth.admin.listUsers();
      const emailById = new Map(userList.users.map((user) => [user.id, user.email ?? ""]));

      setMembers(
        (rows ?? []).map((row) => ({
          userId: row.user_id,
          email: emailById.get(row.user_id) ?? "",
          role: row.role,
        })),
      );
      setLoading(false);
    }

    load();
  }, []);

  if (loading) {
    return <p>Loading settings...</p>;
  }

  return (
    <section>
      <h1>Settings</h1>

      <h2>Organisation</h2>
      <p>{orgName}</p>

      <h2>Team</h2>
      <ul>
        {members.map((member) => (
          <li key={member.userId}>
            {member.email} ({member.role})
          </li>
        ))}
      </ul>
    </section>
  );
}
