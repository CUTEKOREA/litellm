import React from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/shared/Alert";
import { MultiSelect } from "@/components/shared/MultiSelect";
import { installMCPServers } from "@/components/networking";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { toast } from "@/lib/toast";
import { ImportResult } from "../ImportMCPServers/ImportResult";
import type { DiscoverableMCPServer } from "@/components/mcp_tools/types";
import {
  ADMINS_ONLY,
  type CatalogAccess,
  type CatalogGrant,
  type CatalogProgress,
  catalogInstallRequest,
  recordInstall,
} from "./request";

interface CatalogInstallBarProps {
  servers: DiscoverableMCPServer[];
  progress: CatalogProgress | null;
  onProgress: (result: CatalogProgress) => void;
  accessToken: string;
  selected: ReadonlySet<string>;
  onSelectedChange: React.Dispatch<React.SetStateAction<ReadonlySet<string>>>;
  grant: CatalogGrant;
  onGrantChange: (grant: CatalogGrant) => void;
  isAdding: boolean;
  onAddingChange: (isAdding: boolean) => void;
  availableAccessGroups: string[];
  showProxyUrlWarning: boolean;
  onInstalled: () => void;
  onClose: () => void;
}

const ACCESS_CHOICES = [
  { value: "admins", labelKey: "mcpServers.catalogInstall.access.admins" },
  { value: "everyone", labelKey: "mcpServers.catalogInstall.access.everyone" },
  { value: "groups", labelKey: "mcpServers.catalogInstall.access.groups" },
] as const satisfies readonly { value: CatalogAccess; labelKey: string }[];

export const CatalogInstallBar: React.FC<CatalogInstallBarProps> = ({
  servers,
  progress,
  onProgress,
  accessToken,
  selected,
  onSelectedChange,
  grant,
  onGrantChange,
  isAdding,
  onAddingChange,
  availableAccessGroups,
  showProxyUrlWarning,
  onInstalled,
  onClose,
}) => {
  const { t } = useTranslation();
  const { access, groups } = grant;
  const missingGroups = access === "groups" && groups.length === 0;
  if (selected.size === 0 && progress === null) return null;

  const handleAdd = async () => {
    onAddingChange(true);
    const response = await installMCPServers(accessToken, catalogInstallRequest(selected, access, groups));
    onAddingChange(false);
    const next = recordInstall(progress, selected, servers, response);
    const added = response?.imported.length ?? 0;
    if (added) toast.success(t("mcpServers.catalogInstall.added", { count: added }));
    if (added || next.unconfirmed.length) onInstalled();
    if (!progress && added === selected.size && !next.setup.length) {
      onClose();
      return;
    }
    onProgress(next);
    const retry = next.errors.filter(({ name }) => selected.has(name));
    onSelectedChange(new Set(retry.map(({ name }) => name)));
    if (!retry.length) onGrantChange(ADMINS_ONLY);
  };

  const title = (name: string) => servers.find((server) => server.name === name)?.title || name;

  return (
    <div className="space-y-3 border-t border-border pt-4">
      {progress && (
        <div className="max-h-40 overflow-y-auto">
          <ImportResult result={progress} />
          {progress.setup.length > 0 && (
            <p>{t("mcpServers.catalogInstall.setup", { servers: progress.setup.join(", ") })}</p>
          )}
          {progress.unconfirmed.length > 0 && (
            <Alert variant="error">
              <AlertDescription>
                {t("mcpServers.catalogInstall.requestFailed", { servers: progress.unconfirmed.map(title).join(", ") })}
              </AlertDescription>
            </Alert>
          )}
        </div>
      )}
      {showProxyUrlWarning && (
        <Alert variant="warning">
          <AlertDescription>{t("mcpServers.catalogInstall.proxyUrlWarning")}</AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center gap-4">
        <RadioGroup
          aria-label={t("mcpServers.catalogInstall.access.label")}
          className="flex w-auto flex-wrap gap-4"
          value={access}
          disabled={isAdding}
          onValueChange={(value) => onGrantChange({ ...grant, access: value as CatalogAccess })}
        >
          {ACCESS_CHOICES.map(({ value, labelKey }) => (
            <Label key={value} className="font-normal">
              <RadioGroupItem value={value} />
              {t(labelKey)}
            </Label>
          ))}
        </RadioGroup>
        {access === "groups" && (
          <MultiSelect
            className="min-w-56 flex-1"
            options={availableAccessGroups.map((group) => ({ label: group, value: group }))}
            value={groups}
            disabled={isAdding}
            onValueChange={(chosen) => onGrantChange({ ...grant, groups: chosen })}
            placeholder={t("mcpServers.catalogInstall.access.groupsPlaceholder")}
            allowCustomValues
            commitInputOnEnter
            contentSide="top"
          />
        )}
        <Button className="ml-auto" disabled={isAdding || selected.size === 0 || missingGroups} onClick={handleAdd}>
          {isAdding
            ? t("mcpServers.catalogInstall.adding")
            : t("mcpServers.catalogInstall.add", { count: selected.size })}
        </Button>
      </div>
    </div>
  );
};
