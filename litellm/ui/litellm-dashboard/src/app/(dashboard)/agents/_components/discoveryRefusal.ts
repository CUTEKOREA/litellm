import { ApiError } from "@/lib/http/client";

const shown = [
  "invalid_input",
  "unknown_source",
  "scanning_stopped",
  "source_inactive",
  "inventory_changed",
  "unavailable",
] as const;

export type Refusal = (typeof shown)[number];

/** What a queued sync came to. `after` is the last read sent before the answer arrived. */
export type SyncResult = { after: number } & ({ eligible: string } | { refused: Refusal });

/** What a failed discovery request tells the view: the caller lost access, or a code it can explain. */
export function refusal(error: unknown): Refusal | "access_lost" {
  if (!(error instanceof ApiError)) return "unavailable";
  const code = (error.body as { detail?: { code?: unknown } } | null)?.detail?.code;
  // A 404 without a code means the discovery routes are gone.
  const gone = error.status === 404 && typeof code !== "string";
  if (error.status === 401 || error.status === 403 || gone) return "access_lost";
  return shown.find((known) => known === code) ?? "unavailable";
}
