// Each round, as the arena gives it out, to download and to compare.
import type { APIRoute } from "astro";
import { RECORDINGS } from "./recordings.ts";

export const getStaticPaths = () => RECORDINGS.map(({ id, file }) => ({ params: { round: id }, props: { file } }));
export const GET: APIRoute = ({ props }) => new Response(JSON.stringify(props["file"]), { headers: { "content-type": "application/json" } });
