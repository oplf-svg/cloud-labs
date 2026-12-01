import { STATUS } from "../text/machines.ts";

export const GET = () => new Response(STATUS, { headers: { "content-type": "application/json" } });
