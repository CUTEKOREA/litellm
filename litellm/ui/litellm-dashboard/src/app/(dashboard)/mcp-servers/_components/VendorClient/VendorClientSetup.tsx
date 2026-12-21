import React from "react";
import type { MCPServer } from "@/components/mcp_tools/types";
import { GitHubInstallDialog } from "./GitHubInstallDialog";
import { serversMissingClient } from "./saveVendorClient";
import { useGitHubAppReturn } from "./useGitHubAppReturn";
import { VendorClientDialog } from "./VendorClientDialog";

interface VendorClientSetupProps {
  accessToken: string;
  servers: MCPServer[];
  vendor: string | null;
  onSaved: () => Promise<unknown>;
  onClose: () => void;
}

export const VendorClientSetup: React.FC<VendorClientSetupProps> = ({
  accessToken,
  servers,
  vendor,
  onSaved,
  onClose,
}) => {
  const [isReturnClosed, setIsReturnClosed] = React.useState(false);
  const [install, setInstall] = React.useState<{ url: string; open: boolean } | null>(null);
  const { returnedApp, isReturning, forgetApp } = useGitHubAppReturn();
  const openVendor = vendor ?? (returnedApp && !isReturnClosed ? "github" : null);
  if (install && (install.open || !openVendor)) {
    return (
      <GitHubInstallDialog
        installUrl={install.url}
        open={install.open}
        onClose={() => {
          setInstall({ ...install, open: false });
          onClose();
        }}
      />
    );
  }
  if (!openVendor) return null;
  const createdApp = openVendor === "github" ? returnedApp : null;
  const missing = serversMissingClient(servers, openVendor);
  const handleFinished = (clientId: string) => {
    if (createdApp) forgetApp();
    if (createdApp?.client_id === clientId) {
      setInstall({ url: createdApp.installUrl, open: true });
      return;
    }
    if (openVendor === "github") setInstall(null);
    onClose();
  };
  const handleClose = () => {
    if (createdApp) setIsReturnClosed(true);
    if (createdApp && missing.length === 0) forgetApp();
    onClose();
  };
  return (
    <VendorClientDialog
      key={`${openVendor} ${createdApp?.client_id ?? ""}`}
      accessToken={accessToken}
      vendor={openVendor}
      servers={missing}
      createdApp={createdApp}
      isAwaitingApp={openVendor === "github" && isReturning}
      onSaved={onSaved}
      onFinished={handleFinished}
      onClose={handleClose}
    />
  );
};
