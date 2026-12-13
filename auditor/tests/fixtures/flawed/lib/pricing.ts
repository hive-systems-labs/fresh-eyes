const TAX = 0.07;

export function withTax(price: number): string {
  return (price * (1 + TAX)).toFixed(2);
}
