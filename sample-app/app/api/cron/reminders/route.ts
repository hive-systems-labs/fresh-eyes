import { NextResponse } from "next/server";
import { createAdminClient } from "@/lib/supabase/admin";
import { sendReminderEmail } from "@/lib/email";

export const dynamic = "force-dynamic";

// Runs every morning (see the scheduler configuration of the host).
// Emails a reminder for every invoice that is past its due date.
export async function GET() {
  const admin = createAdminClient();
  const today = new Date().toISOString().slice(0, 10);

  const { data: invoices, error } = await admin
    .from("invoices")
    .select("id, number, total_cents, due_date, customers(name, email)")
    .eq("status", "sent")
    .lt("due_date", today);

  if (error) {
    return NextResponse.json({ error: "Could not load invoices" }, { status: 500 });
  }

  let sent = 0;

  for (const invoice of invoices ?? []) {
    const customer = invoice.customers as unknown as { name: string; email: string | null };

    const ok = await sendReminderEmail({
      id: invoice.id,
      number: invoice.number,
      total_cents: invoice.total_cents,
      due_date: invoice.due_date,
      customer_name: customer.name,
      customer_email: customer.email,
    });

    if (ok) {
      sent++;
    }
  }

  return NextResponse.json({ sent });
}
