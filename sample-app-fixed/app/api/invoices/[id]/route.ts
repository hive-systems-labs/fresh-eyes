import { NextResponse } from "next/server";
import { getSessionContext } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

// Returns one invoice with its customer and payments, for the invoice detail view.
export async function GET(_request: Request, { params }: { params: { id: string } }) {
  const session = await getSessionContext();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  // Runs as the signed-in user, so row level security applies to the invoice,
  // the customer and the payments. The explicit org filter is a second check
  // that does not depend on the policies.
  const supabase = createClient();

  const { data: invoice, error } = await supabase
    .from("invoices")
    .select("*, customers(name, email, phone), payments(id, amount_cents, created_at)")
    .eq("id", params.id)
    .eq("org_id", session.orgId)
    .maybeSingle();

  if (error) {
    return NextResponse.json({ error: "Could not load the invoice" }, { status: 500 });
  }
  if (!invoice) {
    // Same answer for "does not exist" and "belongs to another organisation".
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  return NextResponse.json(invoice);
}
