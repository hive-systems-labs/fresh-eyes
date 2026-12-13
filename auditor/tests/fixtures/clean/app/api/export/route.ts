export async function GET() {
  try {
    throw new Error("not built");
  } catch (err: any) {
    console.error(err.stack);
    return new Response(JSON.stringify({ error: "Export failed", ref: "e-1" }), { status: 500 });
  }
}
