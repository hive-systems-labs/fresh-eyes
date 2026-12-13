import { NextResponse } from "next/server";
import { z } from "zod";
import { getSessionContext } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const createSchema = z.object({
  customer_id: z.string().min(1),
  title: z.string().min(1).max(200),
  notes: z.string().max(2000).optional(),
  scheduled_for: z
    .string()
    .regex(/^\d{4}-\d{2}-\d{2}$/)
    .optional(),
});

export async function GET() {
  const session = await getSessionContext();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  try {
    const supabase = createClient();

    const { data: jobs, error } = await supabase
      .from("jobs")
      .select("id, title, status, scheduled_for, customer_id")
      .eq("org_id", session.orgId)
      .order("scheduled_for", { ascending: true })
      .limit(200);

    if (error) {
      throw error;
    }

    return NextResponse.json(jobs);
  } catch (error) {
    // Details stay in the server log; the client gets a generic message.
    console.error("jobs route failed", error);
    return NextResponse.json({ error: "Something went wrong" }, { status: 500 });
  }
}

export async function POST(request: Request) {
  const session = await getSessionContext();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  try {
    const parsed = createSchema.safeParse(await request.json());
    if (!parsed.success) {
      return NextResponse.json({ error: "Invalid request" }, { status: 400 });
    }

    const supabase = createClient();

    // The customer must belong to the caller's organisation.
    const { data: customer } = await supabase
      .from("customers")
      .select("id")
      .eq("id", parsed.data.customer_id)
      .eq("org_id", session.orgId)
      .maybeSingle();

    if (!customer) {
      return NextResponse.json({ error: "Customer not found" }, { status: 404 });
    }

    const { data: job, error } = await supabase
      .from("jobs")
      .insert({
        org_id: session.orgId,
        customer_id: customer.id,
        title: parsed.data.title,
        notes: parsed.data.notes ?? null,
        scheduled_for: parsed.data.scheduled_for ?? null,
        assigned_to: session.userId,
      })
      .select("id, title, status, scheduled_for, customer_id")
      .single();

    if (error) {
      throw error;
    }

    return NextResponse.json(job, { status: 201 });
  } catch (error) {
    // Details stay in the server log; the client gets a generic message.
    console.error("jobs route failed", error);
    return NextResponse.json({ error: "Something went wrong" }, { status: 500 });
  }
}
