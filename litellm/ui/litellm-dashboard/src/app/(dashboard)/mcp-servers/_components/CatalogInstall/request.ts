import type { MCPConnectorImportResponse } from "../ImportMCPServers/mapper";
import type { DiscoverableMCPServer } from "@/components/mcp_tools/types";

export type CatalogAccess = "admins" | "everyone" | "groups";

export interface CatalogGrant {
  access: CatalogAccess;
  groups: string[];
}

export const ADMINS_ONLY: CatalogGrant = { access: "admins", groups: [] };

export interface CatalogInstallRequest {
  servers: string[];
  access_groups: string[];
  allow_all_keys: boolean;
}

export const isOneClick = (server: DiscoverableMCPServer): boolean => {
  const hosted = Boolean(server.url) && !server.self_hosted && !server.localhost_only;
  return hosted && server.transport === "http";
};

export const catalogInstallRequest = (
  servers: ReadonlySet<string>,
  access: CatalogAccess,
  groups: string[],
): CatalogInstallRequest => ({
  servers: [...servers],
  access_groups: access === "groups" ? groups : [],
  allow_all_keys: access === "everyone",
});

export const toggled = (selected: ReadonlySet<string>, names: string[], on: boolean): ReadonlySet<string> =>
  on ? new Set([...selected, ...names]) : new Set([...selected].filter((name) => !names.includes(name)));

export interface CatalogProgress extends MCPConnectorImportResponse {
  unconfirmed: string[];
  setup: string[];
}

export const recordInstall = (
  previous: CatalogProgress | null,
  selected: ReadonlySet<string>,
  servers: DiscoverableMCPServer[],
  response: MCPConnectorImportResponse | null,
): CatalogProgress => {
  const { imported, skipped, errors } = response ?? { imported: [], skipped: [], errors: [] };
  const confirmed = new Set([...imported, ...skipped, ...errors].map(({ name }) => name));
  const needsSetup = servers.filter(
    (server) => server.oauth_client && imported.some(({ name }) => name === server.name),
  );
  return {
    imported: [...(previous?.imported ?? []), ...imported],
    skipped: [...(previous?.skipped ?? []), ...skipped],
    errors: [...(previous?.errors.filter(({ name }) => !selected.has(name)) ?? []), ...errors],
    unconfirmed: [...(previous?.unconfirmed ?? []), ...[...selected].filter((name) => !confirmed.has(name))],
    setup: [...(previous?.setup ?? []), ...needsSetup.map((server) => server.title || server.name)],
  };
};
