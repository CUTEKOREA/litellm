import { parseAsString, useQueryStates } from "nuqs";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { toast } from "@/lib/toast";
import { type CreatedGitHubApp, exchangeGitHubCode, takeGitHubState } from "./github";

export const useGitHubAppReturn = (): { returnedApp: CreatedGitHubApp | null; isReturning: boolean } => {
  const { t } = useTranslation();
  const [{ code, state }, setReturn] = useQueryStates({ code: parseAsString, state: parseAsString });
  const [returnedApp, setReturnedApp] = useState<CreatedGitHubApp | null>(null);
  const [isReturning, setIsReturning] = useState(Boolean(code && state));
  const handled = useRef(false);

  useEffect(() => {
    if (!code || !state || handled.current) return;
    handled.current = true;
    void setReturn({ code: null, state: null }, { history: "replace" });
    const receiveApp = async () => {
      if (takeGitHubState() !== state) {
        toast.error(t("mcpServers.vendorClient.github.stateMismatch"));
        return;
      }
      try {
        setReturnedApp(await exchangeGitHubCode(code));
      } catch {
        toast.error(t("mcpServers.vendorClient.github.exchangeFailed"));
      }
    };
    void receiveApp().finally(() => setIsReturning(false));
  }, [code, state, setReturn, t]);

  return { returnedApp, isReturning };
};
