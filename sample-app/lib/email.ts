interface ReminderInvoice {
  id: string;
  number: string;
  total_cents: number;
  due_date: string;
  customer_name: string;
  customer_email: string | null;
}

/** Sends a payment reminder through the transactional mail provider. */
export async function sendReminderEmail(invoice: ReminderInvoice): Promise<boolean> {
  if (!invoice.customer_email) {
    return false;
  }

  const amount = (invoice.total_cents / 100).toFixed(2);

  const response = await fetch(process.env.MAIL_API_URL!, {
    method: "POST",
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
}
