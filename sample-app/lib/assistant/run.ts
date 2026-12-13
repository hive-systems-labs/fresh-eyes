import { readFile } from "node:fs/promises";
import path from "node:path";
import { runTool, toolDefinitions, type ToolContext } from "@/lib/assistant/tools";

const PROMPT_VERSION = "v2";
const MAX_TOOL_ROUNDS = 4;

interface ChatMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  tool_call_id?: string;
  tool_calls?: { id: string; name: string; arguments: string }[];
}

interface ModelResponse {
  message: ChatMessage;
}

let cachedPrompt: string | null = null;

async function loadPrompt(): Promise<string> {
  if (cachedPrompt) {
    return cachedPrompt;
  }
  const file = path.join(process.cwd(), "lib", "assistant", `prompt.${PROMPT_VERSION}.md`);
  cachedPrompt = await readFile(file, "utf8");
  return cachedPrompt;
}

async function callModel(messages: ChatMessage[]): Promise<ModelResponse> {
  const response = await fetch(process.env.ASSISTANT_API_URL!, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${process.env.ASSISTANT_API_KEY}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ messages, tools: toolDefinitions }),
  });

  if (!response.ok) {
    throw new Error(`Assistant provider returned ${response.status}`);
  }

  return (await response.json()) as ModelResponse;
}

export interface AssistantReply {
  reply: string;
  receipts: { action: string; id: string }[];
}

/** Runs one user message through the model, executing tool calls until it answers. */
export async function runAssistant(ctx: ToolContext, userMessage: string): Promise<AssistantReply> {
  const messages: ChatMessage[] = [
    { role: "system", content: await loadPrompt() },
    { role: "user", content: userMessage },
  ];
  const receipts: { action: string; id: string }[] = [];

  for (let round = 0; round < MAX_TOOL_ROUNDS; round++) {
    const { message } = await callModel(messages);
    messages.push(message);

    if (!message.tool_calls || message.tool_calls.length === 0) {
      return { reply: message.content, receipts };
    }

    for (const call of message.tool_calls) {
      let args: Record<string, unknown> = {};
      try {
        args = JSON.parse(call.arguments);
      } catch {
        // Leave args empty; the tool reports what is missing.
      }

      const result = await runTool(ctx, call.name as Parameters<typeof runTool>[1], args);
      if (result.receipt) {
        receipts.push(result.receipt);
      }

      messages.push({
        role: "tool",
        tool_call_id: call.id,
        content: JSON.stringify(result),
      });
    }
  }

  return {
    reply: "I could not finish that request. Please try again or contact support.",
    receipts,
  };
}
