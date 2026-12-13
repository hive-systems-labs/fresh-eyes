import { timingSafeEqual } from "node:crypto";
import { NextResponse } from "next/server";
import { createAdminClient } from "@/lib/supabase/admin";
import { sendReminderEmail } from "@/lib/email";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

/** Invoices handled per run. The rest are picked up by the next run. */
const BATCH_SIZE = 50;
/** Stop starting new emails after this long, well inside maxDuration. */
const TIME_BUDGET_MS = 45_000;
/** Do not try the same invoice again for this many days, whatever the outcome. */
const REMINDER_INTERVAL_DAYS = 7;

function isAuthorised(request: Request): boolean {
  const secret = process.env.CRON_SECRET;
  if (!secret) {
    // Not configured: refuse everything instead of running open.
    return false;
  }
  const expected = Buffer.from(`Bearer ${secret}`, "utf8");
  const received = Buffer.from(request.headers.get("authorization") ?? "", "utf8");
  return received.length === expected.length && timingSafeEqual(received, expected);
}

// Runs every morning. The scheduler of the host sends
// "Authorization: Bearer <CRON_SECRET>"; any other caller gets 401.
export async function GET(request: Request) {
  if (!isAuthorised(request)) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const startedAt = Date.now();
  const admin = createAdminClient();
  const today = new Date().toISOString().slice(0, 10);
  const attemptedBefore = new Date(
    startedAt - REMINDER_INTERVAL_DAYS * 24 * 60 * 60 * 1000,
  ).toISOString();

  const { data: invoices, error } = await admin
    .from("invoices")
    // Inner join: invoices whose customer has no email address are left out,
    // so they cannot fill the batch run after run.
    .select("id, number, total_cents, due_date, customers!inner(name, email)")
    .eq("status", "sent")
    .lt("due_date", today)
    .not("customers.email", "is", null)
    .or(`last_reminder_attempt_at.is.null,last_reminder_attempt_at.lt.${attemptedBefore}`)
    .order("due_date", { ascending: true })
    .limit(BATCH_SIZE);

  if (error) {
    console.error("reminders: could not load invoices", error.message);
    return NextResponse.json({ error: "Could not load invoices" }, { status: 500 });
  }

  let sent = 0;
  let skipped = 0;

  for (const invoice of invoices ?? []) {
    if (Date.now() - startedAt > TIME_BUDGET_MS) {
      skipped++;
      continue;
    }

    const customer = invoice.customers as unknown as { name: string; email: string | null };

    // Record the attempt first and whatever happens next. An address that the
    // mail provider rejects is then not picked again tomorrow, and the invoices
    // behind it in the queue get their turn.
    await admin
      .from("invoices")
      .update({ last_reminder_attempt_at: new Date().toISOString() })
      .eq("id", invoice.id);

    // sendReminderEmail has its own five second timeout.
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

  if (skipped > 0) {
    console.warn(`reminders: time budget reached, ${skipped} invoices left for the next run`);
  }

  return NextResponse.json({ sent });
}
