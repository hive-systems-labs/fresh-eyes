import { adminDb } from "@/lib/db/admin";

export const tools = {
  get_note: {
    description: "Fetch one note by id",
    parameters: { id: "string" },
    execute: async ({ id }: { id: string }) => {
      const { data } = await adminDb.from("notes").select("id, body").eq("id", id).single();
      return data;
    },
  },
};
