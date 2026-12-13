import { adminDb } from "@/lib/db/admin";

export const tools = {
  get_note: {
    description: "Fetch one note by id",
    parameters: { id: "string" },
    execute: async ({ id }: { id: string }, ctx: { orgId: string }) => {
      const { data } = await adminDb.from("notes").select("id, body").eq("id", id).eq("org_id", ctx.orgId).maybeSingle();
      return data;
    },
  },
  list_plans: {
    description: "List the public price plans",
    parameters: {},
    execute: async () => {
      const { data } = await adminDb.from("plans").select("id, label");
      return data;
    },
  },
};
