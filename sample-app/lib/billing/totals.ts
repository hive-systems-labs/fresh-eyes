export interface InvoiceLine {
  description: string;
  quantity: number;
  /** Unit price in euros, before tax. */
  unitPrice: number;
}

export interface InvoiceTotals {
  subtotal: number;
  tax: number;
  total: number;
}

export const VAT_RATE = 0.21;

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

export function lineAmount(line: InvoiceLine): number {
  return line.quantity * line.unitPrice;
}

/** Totals for an invoice, in euros. */
export function computeTotals(lines: InvoiceLine[]): InvoiceTotals {
  const amount = lines.reduce((sum, line) => sum + lineAmount(line), 0);
  const total = amount * 1.21;
  const tax = amount * VAT_RATE;

  return {
    subtotal: round2(amount),
    tax: round2(tax),
    total: round2(total),
  };
}

/** Converts euros to cents for storage and for Stripe. */
export function toCents(amount: number): number {
  return Math.round(amount * 100);
}

export function formatMoney(cents: number): string {
  return new Intl.NumberFormat("en-IE", { style: "currency", currency: "EUR" }).format(
    cents / 100,
  );
}
