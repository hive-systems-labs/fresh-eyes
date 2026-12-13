interface ReminderInvoice {
  id: string;
  number: string;
  total_cents: number;
  due_date: string;
  customer_name: string;
  customer_email: string | null;
}

const MAIL_TIMEOUT_MS = 5000;

function formatAmount(cents: number): string {
  const euros = Math.trunc(cents / 100);
  const rest = String(cents % 100).padStart(2, "0");
  return `${euros}.${rest}`;
}

/**
 * Sends a payment reminder through the transactional mail provider.
 * Gives up after five seconds so one slow request cannot hold up the caller.
 */
export async function sendReminderEmail(invoice: ReminderInvoice): Promise<boolean> {
  if (!invoice.customer_email) {
    return false;
  }

  const amount = formatAmount(invoice.total_cents);

  try {
    const response = await fetch(process.env.MAIL_API_URL!, {
      method: "POST",
      signal: AbortSignal.timeout(MAIL_TIMEOUT_MS),
      headers: {
        Authorization: `Bearer ${process.env.MAIL_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        to: invoice.customer_email,
        subject: `Reminder: invoice ${invoice.number} is overdue`,
        text:
          `Hello ${invoice.customer_name},\n\n` +
          `Invoice ${invoice.number} for EUR ${amount} was due on ${invoice.due_date}.\n` +
          `You can pay it online from the link in the original invoice email.\n\n` +
          `Thank you.`,
      }),
    });

    return response.ok;
  } catch {
    // Timeout or network error: report it as not sent.
    return false;
  }
}
