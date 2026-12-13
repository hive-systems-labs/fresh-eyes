"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import { getSessionContext } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import { computeTotals } from "@/lib/billing/totals";

const lineSchema = z.object({
  description: z.string().min(1).max(200),
  // Integers only: the form converts what the user typed before it calls this action.
  quantityMilli: z.number().int().positive().max(10_000_000),
  unitPriceCents: z.number().int().nonnegative().max(100_000_000),
});

const invoiceSchema = z.object({
  customerId: z.string().min(1),
  jobId: z.string().min(1).optional(),
  dueDate: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
  lines: z.array(lineSchema).min(1).max(50),
});

export type CreateInvoiceInput = z.infer<typeof invoiceSchema>;

export async function createInvoice(input: CreateInvoiceInput) {
  const session = await getSessionContext();
  if (!session) {
    return { ok: false as const, error: "Not signed in." };
  }

  const parsed = invoiceSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false as const, error: "The invoice is not valid." };
  }

  const totals = computeTotals(parsed.data.lines);
  const supabase = createClient();

  const { count } = await supabase
    .from("invoices")
    .select("id", { count: "exact", head: true })
    .eq("org_id", session.orgId);

  const number = `INV-${String((count ?? 0) + 1).padStart(4, "0")}`;

  const { data: invoice, error } = await supabase
    .from("invoices")
    .insert({
      org_id: session.orgId,
      customer_id: parsed.data.customerId,
      job_id: parsed.data.jobId ?? null,
      number,
      subtotal_cents: totals.subtotalCents,
      tax_cents: totals.taxCents,
      total_cents: totals.totalCents,
      status: "draft",
      due_date: parsed.data.dueDate,
    })
    .select("id")
    .single();

  if (error || !invoice) {
    return { ok: false as const, error: "The invoice could not be saved." };
  }

  revalidatePath("/invoices");
  return { ok: true as const, id: invoice.id };
}
