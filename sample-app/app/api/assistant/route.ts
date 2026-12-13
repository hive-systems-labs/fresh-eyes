import { NextResponse } from "next/server";
import { z } from "zod";
import { getSessionContext } from "@/lib/auth/session";
import { runAssistant } from "@/lib/assistant/run";

const bodySchema = z.object({
  message: z.string().min(1).max(4000),
});

// Support assistant: one user message in, one reply out.
export async function POST(request: Request) {
  const session = await getSessionContext();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  let json: unknown;
  try {
    json = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON" }, { status: 400 });
  }

  const parsed = bodySchema.safeParse(json);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid request" }, { status: 400 });
  }

  try {
    const result = await runAssistant(
      { userId: session.userId, orgId: session.orgId, role: session.role },
      parsed.data.message,
    );
    return NextResponse.json(result);
  } catch (error) {
    console.error("assistant failed", error);
    return NextResponse.json({ error: "The assistant is not available" }, { status: 502 });
  }
}
