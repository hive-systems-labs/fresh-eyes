import Stripe from "stripe";

export const stripe = new Stripe(process.env.STRIPE_SECRET_KEY!, {
  apiVersion: "2024-06-20",
  typescript: true,
});

/** Creates a Checkout session for an invoice and returns its URL. */
export async function createCheckoutSession(invoice: {
  id: string;
  number: string;
  total_cents: number;
  org_id: string;
}): Promise<string> {
  const session = await stripe.checkout.sessions.create({
    mode: "payment",
    line_items: [
      {
        quantity: 1,
        price_data: {
          currency: "eur",
          unit_amount: invoice.total_cents,
          product_data: { name: `Invoice ${invoice.number}` },
        },
      },
    ],
    metadata: { invoice_id: invoice.id, org_id: invoice.org_id },
    success_url: `${process.env.NEXT_PUBLIC_APP_URL}/invoices?paid=${invoice.id}`,
    cancel_url: `${process.env.NEXT_PUBLIC_APP_URL}/invoices`,
  });

  return session.url!;
}
