import { createAdminClient } from "@/lib/supabase/admin";
import { sendReminderEmail } from "@/lib/email";
import { stripe } from "@/lib/stripe";
import type { Role } from "@/lib/auth/session";

export interface ToolContext {
  userId: string;
  orgId: string;
  role: Role;
}

export interface ToolResult {
  ok: boolean;
  data?: unknown;
  error?: string;
  /** Present when the tool changed something. The assistant quotes it back. */
  receipt?: { action: string; id: string };
}

export const toolDefinitions = [
  {
    name: "lookup_invoice",
    description: "Look up one invoice by its id and return its status, amounts and customer.",
    parameters: {
      type: "object",
      properties: { id: { type: "string", description: "Invoice id, for example inv_123" } },
      required: ["id"],
    },
  },
  {
    name: "list_open_invoices",
    description: "List the unpaid invoices of the organisation.",
    parameters: { type: "object", properties: {} },
  },
  {
    name: "send_reminder",
    description: "Email a payment reminder to the customer of an unpaid invoice.",
    parameters: {
      type: "object",
      properties: { invoice_id: { type: "string" } },
      required: ["invoice_id"],
    },
  },
  {
    name: "issue_refund",
    description: "Refund a paid invoice, fully or partly. Owners only.",
    parameters: {
      type: "object",
      properties: {
        invoice_id: { type: "string" },
        amount_cents: { type: "integer", description: "Amount to refund, in cents" },
      },
      required: ["invoice_id", "amount_cents"],
    },
  },
] as const;

type ToolName = (typeof toolDefinitions)[number]["name"];

const INVOICE_COLUMNS =
  "id, org_id, number, status, subtotal_cents, tax_cents, total_cents, due_date, paid_at, customers(name, email)";

async function lookupInvoice(ctx: ToolContext, args: { id: string }): Promise<ToolResult> {
  const admin = createAdminClient();

  const { data: invoice, error } = await admin
    .from("invoices")
    .select(INVOICE_COLUMNS)
    .eq("id", args.id)
    .eq("org_id", ctx.orgId)
    .maybeSingle();

  if (error) {
    return { ok: false, error: "Could not load the invoice." };
  }
  if (!invoice) {
    return { ok: false, error: "Invoice not found." };
  }

  return { ok: true, data: invoice };
}

async function listOpenInvoices(ctx: ToolContext): Promise<ToolResult> {
  const admin = createAdminClient();

  const { data: invoices, error } = await admin
    .from("invoices")
    .select(INVOICE_COLUMNS)
    .eq("org_id", ctx.orgId)
    .eq("status", "sent")
    .order("due_date", { ascending: true })
    .limit(20);

  if (error) {
    return { ok: false, error: "Could not load invoices." };
  }

  return { ok: true, data: invoices };
}

async function sendReminder(ctx: ToolContext, args: { invoice_id: string }): Promise<ToolResult> {
  const admin = createAdminClient();

  const { data: invoice } = await admin
    .from("invoices")
    .select("id, number, status, total_cents, due_date, customers(name, email)")
    .eq("id", args.invoice_id)
    .eq("org_id", ctx.orgId)
    .maybeSingle();

  if (!invoice) {
    return { ok: false, error: "Invoice not found." };
  }
  if (invoice.status !== "sent") {
    return { ok: false, error: "Only unpaid, sent invoices can get a reminder." };
  }

  const customer = invoice.customers as unknown as { name: string; email: string | null };
  const sent = await sendReminderEmail({
    id: invoice.id,
    number: invoice.number,
    total_cents: invoice.total_cents,
    due_date: invoice.due_date,
    customer_name: customer.name,
    customer_email: customer.email,
  });

  if (!sent) {
    return { ok: false, error: "The reminder could not be sent." };
  }

  return { ok: true, receipt: { action: "reminder_sent", id: invoice.id } };
}

async function issueRefund(
  ctx: ToolContext,
  args: { invoice_id: string; amount_cents: number },
): Promise<ToolResult> {
  if (ctx.role !== "owner") {
    return { ok: false, error: "Only an owner can issue refunds." };
  }

  const admin = createAdminClient();

  const { data: invoice } = await admin
    .from("invoices")
    .select("id, org_id, status, total_cents")
    .eq("id", args.invoice_id)
    .eq("org_id", ctx.orgId)
    .maybeSingle();

  if (!invoice || invoice.status !== "paid") {
    return { ok: false, error: "A paid invoice with that id was not found." };
  }
  if (!Number.isInteger(args.amount_cents) || args.amount_cents <= 0) {
    return { ok: false, error: "The refund amount is not valid." };
  }
  if (args.amount_cents > invoice.total_cents) {
    return { ok: false, error: "The refund is larger than the invoice total." };
  }

  const { data: payment } = await admin
    .from("payments")
    .select("stripe_payment_intent")
    .eq("invoice_id", invoice.id)
    .eq("org_id", ctx.orgId)
    .order("created_at", { ascending: false })
    .limit(1)
    .maybeSingle();

  if (!payment?.stripe_payment_intent) {
    return { ok: false, error: "No card payment was found for this invoice." };
  }

  const refund = await stripe.refunds.create({
    payment_intent: payment.stripe_payment_intent,
    amount: args.amount_cents,
  });

  const { data: row } = await admin
    .from("refunds")
    .insert({
      org_id: ctx.orgId,
      invoice_id: invoice.id,
      amount_cents: args.amount_cents,
      stripe_refund_id: refund.id,
      created_by: ctx.userId,
    })
    .select("id")
    .single();

  return { ok: true, receipt: { action: "refund_issued", id: row?.id ?? refund.id } };
}

export async function runTool(
  ctx: ToolContext,
  name: ToolName,
  args: Record<string, unknown>,
): Promise<ToolResult> {
  switch (name) {
    case "lookup_invoice":
      return lookupInvoice(ctx, args as { id: string });
    case "list_open_invoices":
      return listOpenInvoices(ctx);
    case "send_reminder":
      return sendReminder(ctx, args as { invoice_id: string });
    case "issue_refund":
      return issueRefund(ctx, args as { invoice_id: string; amount_cents: number });
    default:
      return { ok: false, error: `Unknown tool: ${name}` };
  }
}
