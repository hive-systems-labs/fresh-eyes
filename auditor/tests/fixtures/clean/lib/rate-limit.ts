const seen = new Map<string, number>();

export async function rateLimit(req: Request): Promise<boolean> {
  const key = req.headers.get("x-forwarded-for") ?? "unknown";
  const count = (seen.get(key) ?? 0) + 1;
  seen.set(key, count);
  return count <= 20;
}
