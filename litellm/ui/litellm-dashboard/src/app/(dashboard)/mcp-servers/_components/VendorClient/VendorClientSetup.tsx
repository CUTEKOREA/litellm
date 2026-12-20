import React from "react";
import type { MCPServer } from "@/components/mcp_tools/types";
import type { CreatedGitHubApp } from "./github";
import { GitHubInstallDialog } from "./GitHubInstallDialog";
import { serversMissingClient } from "./saveVendorClient";
import { useGitHubAppReturn } from "./useGitHubAppReturn";
import { useLeaveWarning } from "./useLeaveWarning";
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
  const [savedApp, setSavedApp] = React.useState<CreatedGitHubApp | null>(null);
  const { returnedApp, isReturning, forgetApp } = useGitHubAppReturn();
  useLeaveWarning(returnedApp !== null);
  if (savedApp) {
    return (
      <GitHubInstallDialog
        app={savedApp}
        onClose={() => {
          setSavedApp(null);
          onClose();
        }}
      />
    );
  }
  const openVendor = vendor ?? (returnedApp && !isReturnClosed ? "github" : null);
  if (!openVendor) return null;
  const createdApp = openVendor === "github" ? returnedApp : null;
  const handleFinished = (clientId: string) => {
    if (createdApp) forgetApp();
    if (createdApp?.client_id === clientId) setSavedApp(createdApp);
    else onClose();
  };
  return (
    <VendorClientDialog
      key={`${openVendor} ${createdApp?.client_id ?? ""}`}
      accessToken={accessToken}
      vendor={openVendor}
      servers={serversMissingClient(servers, openVendor)}
      createdApp={createdApp}
      isAwaitingApp={openVendor === "github" && isReturning}
      onSaved={onSaved}
      onFinished={handleFinished}
      onClose={() => {
        if (createdApp) setIsReturnClosed(true);
        onClose();
      }}
    />
  );
};
