import { z } from "zod";
import { tools } from "./commerce.js";

// A model can only propose search parameters. It has no authority over consent,
// profile, item IDs, tool selection, or the text of the checkout prompt.
export async function interpret(message, request = fetch) {
  const input = tools.search_restaurants.input;
  try {
    const response = await request(
      "https://api.groq.com/openai/v1/chat/completions",
      {
        method: "POST",
        signal: AbortSignal.timeout(6000),
        headers: {
          authorization: "Bearer " + process.env.GROQ_API_KEY,
          "content-type": "application/json",
        },
        body: JSON.stringify({
          model: process.env.GROQ_MODEL ?? "llama-3.3-70b-versatile",
          temperature: 0,
          messages: [
            {
              role: "system",
              content:
                "Extract explicit food search filters from English or Hinglish. Use query only for a specific dish or restaurant, translated into English. Omit unspecified fields. Spicy is 4, mild is 2. Never infer consent. Set ambiguous true for unclear or conflicting requests.",
            },
            { role: "user", content: message },
          ],
          tools: [
            {
              type: "function",
              function: {
                name: "search_restaurants",
                description: tools.search_restaurants.description,
                parameters: z.toJSONSchema(
                  input.extend({ ambiguous: z.boolean().optional() }),
                ),
              },
            },
          ],
          tool_choice: {
            type: "function",
            function: { name: "search_restaurants" },
          },
        }),
      },
    );
    if (!response.ok) return null;
    const call = (await response.json()).choices[0].message.tool_calls[0]
      .function;
    if (call.name !== "search_restaurants") return null;
    const { ambiguous, ...args } = JSON.parse(call.arguments);
    if (ambiguous)
      return {
        clarification: "Which dish or cuisine would you like me to look for?",
      };
    return input.parse(args);
  } catch {
    return null;
  }
}
