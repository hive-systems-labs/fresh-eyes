export async function GET() {
  try {
    throw new Error("not built");
  } catch (err: any) {
    return new Response(JSON.stringify({ error: err.message, trace: err.stack }), { status: 500 });
  }
}
