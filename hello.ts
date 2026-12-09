import { timingSafeEqual } from "node:crypto";
import { createRealtime, rawSql } from "@neon/realtime/server";

export default {
  async fetch(request: Request): Promise<Response> {
    const headers = { "Cache-Control": "no-store" };
    if (request.method !== "POST" || new URL(request.url).pathname !== "/seal") {
      return new Response(null, { status: 404, headers });
    }

    const key = process.env.ARR_NEON_FUNCTION_KEY;
    const secret = process.env.ARR_REALTIME_SEAL_SECRET;
    const database = process.env.DATABASE_URL;
    if (!key) {
      return new Response(null, { status: 503, headers });
    }
    const sent = Buffer.from(request.headers.get("Authorization") ?? "");
    const expected = Buffer.from(`Bearer ${key}`);
    if (sent.length !== expected.length || !timingSafeEqual(sent, expected)) {
      return new Response(null, { status: 401, headers });
    }

    if (!secret || !database) {
      return new Response(null, { status: 503, headers });
    }

    const input = await request.json().catch(() => null);
    if (typeof input?.signalKey !== "string" || !/^[0-9a-f]{64}$/.test(input.signalKey)) {
      return new Response(null, { status: 400, headers });
    }

    const db = decodeURIComponent(new URL(database).pathname.slice(1));
    const realtime = createRealtime({ secret, db });
    const query = rawSql<{ revision: string }>(
      "SELECT revision::text AS revision FROM arr.return_signals WHERE signal_key = $1::text",
      [input.signalKey],
    );
    return Response.json(await realtime.seal({ query }), { headers });
  },
};
