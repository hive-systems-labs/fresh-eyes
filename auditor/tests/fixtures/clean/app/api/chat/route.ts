import OpenAI from "openai";
import { rateLimit } from "@/lib/rate-limit";

const client = new OpenAI();

export async function POST(req: Request) {
  if (!(await rateLimit(req))) {
    return new Response("Too many requests", { status: 429 });
  }
  const { message } = await req.json();
  const answer = await client.chat.completions.create({ model: "x", messages: [{ role: "user", content: message }] });
  return Response.json({ answer });
}
