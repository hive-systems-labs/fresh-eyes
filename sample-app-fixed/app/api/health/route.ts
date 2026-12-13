import { NextResponse } from "next/server";

// Public on purpose: the uptime monitor calls this without credentials.
// It returns no data about the app, its users or its configuration.
export async function GET() {
  return NextResponse.json({ status: "ok" });
}
