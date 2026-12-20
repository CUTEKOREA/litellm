import { skipToken, useQuery, useQueryClient } from "@tanstack/react-query";
import { parseAsString, useQueryStates } from "nuqs";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { toast } from "@/lib/toast";
import { getCookie } from "@/utils/cookieUtils";
import { type CreatedGitHubApp, exchangeGitHubCode, takeGitHubState } from "./github";

const RETURN_PARAMS = { code: parseAsString, state: parseAsString };
const RETURNED_APP = ["returnedGitHubApp"];

interface GitHubAppReturn {
  returnedApp: CreatedGitHubApp | null;
  isReturning: boolean;
  forgetApp: () => void;
}

/** GitHub hands the secret over once, so an unsaved app and its leave warning outlive a visit to another page. */
export const useGitHubAppReturn = (): GitHubAppReturn => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [{ code, state }, setReturn] = useQueryStates(RETURN_PARAMS);
  const { data, isFetching } = useQuery<CreatedGitHubApp>({
    queryKey: RETURNED_APP,
    queryFn: skipToken,
    gcTime: Infinity,
  });
  const handled = useRef(false);

  useEffect(() => {
    if (!code || !state || handled.current) return;
    handled.current = true;
    void setReturn({ code: null, state: null }, { history: "replace" });
    if (takeGitHubState() !== state) {
      toast.error(t("mcpServers.vendorClient.github.stateMismatch"));
      return;
    }
    const hadSession = Boolean(getCookie("token"));
    let askedSinceSignOut = false;
    window.addEventListener("beforeunload", (event) => {
      const app = queryClient.getQueryState(RETURNED_APP);
      if (!app?.data && app?.fetchStatus !== "fetching") return;
      // Once the session ends, every component redirects to login on its own, so ask once until the next sign-in.
      const isSignedOut = hadSession && !getCookie("token");
      if (!isSignedOut || !askedSinceSignOut) event.preventDefault();
      askedSinceSignOut = isSignedOut;
    });
    const receiveOnce = {
      queryKey: RETURNED_APP,
      queryFn: () => exchangeGitHubCode(code),
      gcTime: Infinity,
      retry: false,
    };
    queryClient.fetchQuery(receiveOnce).catch(() => toast.error(t("mcpServers.vendorClient.github.exchangeFailed")));
  }, [code, state, setReturn, queryClient, t]);

  return {
    returnedApp: data ?? null,
    isReturning: Boolean(code && state) || isFetching,
    forgetApp: () => queryClient.removeQueries({ queryKey: RETURNED_APP }),
  };
};
