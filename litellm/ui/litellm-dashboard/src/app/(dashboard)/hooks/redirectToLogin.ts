import { getProxyBaseUrl, getUiPageUrl } from "@/components/networking";
import { buildLoginUrlWithReturn, getLoginUrl, storeReturnUrl } from "@/utils/returnUrlUtils";

let isRedirecting = false;

/** When a session ends, every component on the page calls this, and a page that warns before leaving would ask each time. */
export const redirectToLogin = () => {
  if (isRedirecting) return;
  isRedirecting = true;
  storeReturnUrl();
  const baseLoginUrl = getUiPageUrl(getLoginUrl(getProxyBaseUrl()));
  window.location.replace(buildLoginUrlWithReturn(baseLoginUrl));
  setTimeout(() => {
    isRedirecting = false;
  });
};
