// Step 10: a server in TypeScript. Same protocol, so the Python client can call it.
// Setup (once):  npm install
// Try it:        python code10_client.py      (needs Node.js 22.18 or newer)
import { McpServer } from "@modelcontextprotocol/server";
import { serveStdio } from "@modelcontextprotocol/server/stdio";
import { z } from "zod";

const RATES: Record<string, number> = { exempt: 0, essential: 5, standard: 18, luxury: 40 };

function createServer() {
  const server = new McpServer({ name: "gst", version: "1.0.0" });

  server.registerTool(
    "add_gst",
    {
      description: "Add GST to an amount in rupees. The rates here are examples for class.",
      inputSchema: z.object({
        amount: z.number().positive().describe("Amount before tax, for example 9900"),
        category: z.enum(["exempt", "essential", "standard", "luxury"]),
      }),
      outputSchema: z.object({ rate: z.number(), tax: z.number(), total: z.number() }),
      annotations: { readOnlyHint: true },
    },
    async ({ amount, category }) => {
      const rate = RATES[category];
      const tax = Math.round(amount * rate) / 100;
      const result = { rate, tax, total: amount + tax };
      return { content: [{ type: "text", text: JSON.stringify(result) }], structuredContent: result };
    },
  );
  return server;
}

serveStdio(createServer);
console.error("gst server ready"); // stderr is safe. console.log would break the protocol.
