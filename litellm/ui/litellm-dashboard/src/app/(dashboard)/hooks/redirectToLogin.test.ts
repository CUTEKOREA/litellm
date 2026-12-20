/* @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { redirectToLogin } from "./redirectToLogin";

vi.mock("@/components/networking", () => ({
  getProxyBaseUrl: () => "http://proxy.example",
  getUiPageUrl: (url: string) => url,
}));

describe("redirectToLogin", () => {
  const originalLocation = window.location;
  const replace = vi.fn();

  beforeEach(() => {
    Object.defineProperty(window, "location", {
      value: { ...originalLocation, href: "http://proxy.example/ui/teams/", pathname: "/ui/teams/", replace },
      writable: true,
    });
  });

  afterEach(() => {
    Object.defineProperty(window, "location", { value: originalLocation, writable: true });
  });

  it("leaves once when several components ask together, and again when asked later", async () => {
    redirectToLogin();
    redirectToLogin();
    redirectToLogin();
    expect(replace).toHaveBeenCalledOnce();
    expect(replace).toHaveBeenCalledWith(expect.stringContaining("/login"));

    await new Promise((resolve) => setTimeout(resolve));
    redirectToLogin();
    expect(replace).toHaveBeenCalledTimes(2);
  });
});
