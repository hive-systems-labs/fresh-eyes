export interface InvoiceLine {
  description: string;
  /** Quantity in thousandths, so 1.5 hours is 1500. Integer. */
  quantityMilli: number;
  /** Unit price in cents, before tax. Integer. */
  unitPriceCents: number;
}

export interface InvoiceTotals {
  subtotalCents: number;
  taxCents: number;
  totalCents: number;
}

/** VAT rate in basis points: 2100 is 21%. */
export const VAT_RATE_BASIS_POINTS = 2100;

/** Integer division of two non-negative integers, rounding half up. */
function divideRoundHalfUp(numerator: number, denominator: number): number {
  return Math.floor((2 * numerator + denominator) / (2 * denominator));
}

function assertSafeInteger(value: number, name: string): void {
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new RangeError(`${name} must be a non-negative integer`);
  }
}

/** Amount of one line in cents, rounded half up once. */
export function lineAmountCents(line: InvoiceLine): number {
  assertSafeInteger(line.quantityMilli, "quantityMilli");
  assertSafeInteger(line.unitPriceCents, "unitPriceCents");
  return divideRoundHalfUp(line.quantityMilli * line.unitPriceCents, 1000);
}

/**
 * Totals for an invoice, in integer cents.
 * Tax is rounded once on the subtotal and the total is the exact sum of the
 * two, so subtotal + tax always equals the total.
 */
export function computeTotals(lines: InvoiceLine[]): InvoiceTotals {
  const subtotalCents = lines.reduce((sum, line) => sum + lineAmountCents(line), 0);
  assertSafeInteger(subtotalCents, "subtotalCents");

  const taxCents = divideRoundHalfUp(subtotalCents * VAT_RATE_BASIS_POINTS, 10000);

  return {
    subtotalCents,
    taxCents,
    totalCents: subtotalCents + taxCents,
  };
}

export function formatMoney(cents: number): string {
  return new Intl.NumberFormat("en-IE", { style: "currency", currency: "EUR" }).format(
    cents / 100,
  );
}
