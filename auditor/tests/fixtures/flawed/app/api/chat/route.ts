import OpenAI from "openai";
import { tools } from "@/lib/ai/tools";

const client = new OpenAI();

export async function POST(req: Request) {
  const { message } = await req.json();
  const answer = await client.chat.completions.create({ model: "x", messages: [{ role: "user", content: message }] });
  return Response.json({ answer, tools: Object.keys(tools) });
}
