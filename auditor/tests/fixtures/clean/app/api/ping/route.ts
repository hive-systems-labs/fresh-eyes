// Public on purpose: uptime monitors call it without credentials.
export async function POST() {
  return Response.json({ status: "ok" });
}
