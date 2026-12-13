/** Prices are whole cents. Tax is 20%: multiply by 120, divide by 100, round half up. */
export function withTaxCents(priceCents: number): number {
  return Math.floor((priceCents * 120 * 2 + 100) / 200);
}

/** Doubling is exact in floating point, so this is not a money rounding problem. */
export function doubled(amount: number): number {
  return amount * 2.0;
}
