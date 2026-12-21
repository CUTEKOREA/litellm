import { getProxyBaseUrl, getUiPageUrl } from "@/components/networking";
import { buildLoginUrlWithReturn, getLoginUrl, storeReturnUrl } from "@/utils/returnUrlUtils";

let isRedirecting = false;
let leaveWarning: "armed" | "shown" | null = null;

export const resetLoginWarning = () => {
  if (leaveWarning === "shown") leaveWarning = "armed";
};

export const warnBeforeLeaving = () => {
  leaveWarning = "armed";
  const warn = (event: BeforeUnloadEvent) => event.preventDefault();
  window.addEventListener("beforeunload", warn);
  return () => {
    window.removeEventListener("beforeunload", warn);
    leaveWarning = null;
  };
};

/** When a session ends, every component on the page calls this, and a page that warns before leaving would ask each time. */
export const redirectToLogin = () => {
  if (isRedirecting || leaveWarning === "shown") return;
  if (leaveWarning === "armed") leaveWarning = "shown";
  isRedirecting = true;
  storeReturnUrl();
  const baseLoginUrl = getUiPageUrl(getLoginUrl(getProxyBaseUrl()));
  window.location.replace(buildLoginUrlWithReturn(baseLoginUrl));
  setTimeout(() => {
    isRedirecting = false;
  });
};
