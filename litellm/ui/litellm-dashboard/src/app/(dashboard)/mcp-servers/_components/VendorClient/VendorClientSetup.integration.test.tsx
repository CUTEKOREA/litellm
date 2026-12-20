import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchDiscoverableMCPServers, fetchMCPServers, updateMCPServer } from "@/components/networking";
import type { MCPServer } from "@/components/mcp_tools/types";
import { toast } from "@/lib/toast";
import { clearTokenCookies, storeLoginToken } from "@/utils/cookieUtils";
import { getSecureItem, setSecureItem } from "@/utils/secureStorage";
import { VendorClientSetup } from "./VendorClientSetup";

vi.mock("@/components/networking", () => ({
  fetchDiscoverableMCPServers: vi.fn(),
  fetchMCPServers: vi.fn(),
  updateMCPServer: vi.fn(),
  getProxyBaseUrl: () => "",
  serverRootPath: "",
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const server = (name: string, fields: Partial<MCPServer>) =>
  ({
    server_id: `id-${name}`,
    server_name: name,
    alias: name,
    url: `https://${name}.example/mcp`,
    ...fields,
  }) as MCPServer;

const servers = [
  server("gmail", { needs_oauth_client: "google" }),
  server("drive", { needs_oauth_client: "google", url: " https://Drive.example/mcp#tools" }),
  server("from_config", { needs_oauth_client: "google", is_config: true }),
  server("github", { needs_oauth_client: "github" }),
  server("azure_devops", { needs_oauth_client: "microsoft" }),
  server("notion", { needs_oauth_client: null }),
];

let queryClient: QueryClient;
const leavePage = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));

const renderSetup = (vendor: string | null, searchParams = "", listed = servers) => {
  const onSaved = vi.fn().mockResolvedValue(undefined);
  const onClose = vi.fn();
  const onUrlUpdate = vi.fn();
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const page = (isOpen: boolean) => (
    <NuqsTestingAdapter
      searchParams={searchParams}
      onUrlUpdate={onUrlUpdate}
      resetUrlUpdateQueueOnMount={false}
      hasMemory
    >
      <QueryClientProvider client={queryClient}>
        {isOpen && (
          <VendorClientSetup accessToken="tok" servers={listed} vendor={vendor} onSaved={onSaved} onClose={onClose} />
        )}
      </QueryClientProvider>
    </NuqsTestingAdapter>
  );
  const { rerender } = render(page(true));
  const visitAnotherPage = () => rerender(page(false));
  const comeBack = () => rerender(page(true));
  return { onSaved, onClose, onUrlUpdate, visitAnotherPage, comeBack };
};

const fill = (id: string, secret: string) => {
  fireEvent.change(screen.getByLabelText("Client ID"), { target: { value: id } });
  fireEvent.change(screen.getByLabelText("Client secret"), { target: { value: secret } });
};

describe("VendorClientSetup", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
    vi.mocked(updateMCPServer).mockResolvedValue({});
    vi.mocked(fetchMCPServers).mockResolvedValue(servers);
    vi.mocked(fetchDiscoverableMCPServers).mockResolvedValue({
      servers: [
        {
          name: "gmail",
          title: "Gmail",
          url: "https://gmail.example/mcp/",
          oauth_client: {
            vendor: "google",
            setup_url: "https://google.example/setup",
            scopes: ["mail.read", "mail.send"],
          },
        },
        {
          name: "drive",
          title: "Drive",
          url: "https://drive.example:443/mcp",
          oauth_client: { vendor: "google", setup_url: "https://google.example/drive", scopes: ["mail.read"] },
        },
        {
          name: "azure_devops",
          title: "Azure DevOps",
          url: "https://azure_devops.example/mcp",
          oauth_client: { vendor: "microsoft", setup_url: "https://microsoft.example/setup" },
        },
      ],
      categories: [],
      oauth_callback_url: "https://gateway.example.com/callback",
    });
  });
  afterEach(() => {
    clearTokenCookies();
    vi.unstubAllGlobals();
    queryClient.clear();
  });

  it("saves one client on every server of the vendor and leaves the others alone", async () => {
    const { onSaved, onClose } = renderSetup("google");
    expect(screen.getByText("Used by: gmail, drive")).toBeInTheDocument();
    expect(await screen.findByText("https://gateway.example.com/callback")).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["Open the setup guide for Gmail", "https://google.example/setup"],
      ["Open the setup guide for Drive", "https://google.example/drive"],
    ]);
    expect(screen.getByText("Scopes to allow on it: mail.read mail.send")).toBeInTheDocument();

    fill(" client-1 ", "");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fill(" client-1 ", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const credentials = { client_id: "client-1", client_secret: "<SECRET>" };
    expect(vi.mocked(updateMCPServer).mock.calls).toEqual([
      ["tok", { server_id: "id-gmail", credentials }],
      ["tok", { server_id: "id-drive", credentials }],
    ]);
    expect(onSaved).toHaveBeenCalledOnce();
  });

  it("names the servers that failed and retries only those", async () => {
    vi.mocked(updateMCPServer).mockImplementation(async (_token, body) => {
      if (body.server_id === "id-drive") throw new Error("unavailable");
    });
    const { onClose } = renderSetup("google");
    fill("client-1", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Not saved for: drive. Save again to retry.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Client ID")).toBeDisabled();

    vi.mocked(updateMCPServer).mockClear().mockResolvedValue({});
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(vi.mocked(updateMCPServer).mock.calls.map(([, body]) => body.server_id)).toEqual(["id-drive"]);
  });

  it("keeps a client another admin saved after the page was loaded", async () => {
    vi.mocked(fetchMCPServers).mockResolvedValue([
      server("gmail", { needs_oauth_client: null }),
      server("drive", { needs_oauth_client: "google" }),
    ]);
    const { onClose } = renderSetup("google");
    fill("client-1", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(vi.mocked(updateMCPServer).mock.calls.map(([, body]) => body.server_id)).toEqual(["id-drive"]);
  });

  it("finishes on retry when the client was saved but the reply was lost", async () => {
    vi.mocked(updateMCPServer).mockRejectedValue(new Error("timeout"));
    const { onClose } = renderSetup("github");
    fill("client-1", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Not saved for: github. Save again to retry.");
    vi.mocked(fetchMCPServers).mockResolvedValue([server("github", { needs_oauth_client: null })]);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(updateMCPServer).toHaveBeenCalledOnce();
  });

  it("saves nothing when the server list cannot be read", async () => {
    vi.mocked(fetchMCPServers).mockRejectedValue(new Error("offline"));
    renderSetup("github");
    fill("client-1", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Not saved for: github. Save again to retry.")).toBeInTheDocument();
    expect(updateMCPServer).not.toHaveBeenCalled();
  });

  it("cannot be edited or closed while it is saving", async () => {
    let finish = () => {};
    vi.mocked(updateMCPServer).mockImplementation(() => new Promise<void>((resolve) => (finish = resolve)));
    const { onClose } = renderSetup("github");
    fill("client-1", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByLabelText("Client ID")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();
    finish();
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
  });

  it("finishes a GitHub App this tab started and points to the install page", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    const reply = {
      client_id: "Iv1.abc",
      client_secret: "<SECRET>",
      html_url: "https://github.com/apps/x",
      pem: "<PEM>",
    };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(reply), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);

    const { onUrlUpdate } = renderSetup(null, "?code=once&state=mine&tab=servers");
    expect(await screen.findByLabelText("Client ID")).toHaveValue("Iv1.abc");
    await waitFor(() => expect(onUrlUpdate.mock.lastCall?.[0].queryString).toBe("?tab=servers"));
    const stored = Object.keys(window.sessionStorage).map((key) => getSecureItem(key));
    expect(stored.join()).not.toContain("SECRET");
    expect(leavePage()).toBe(false);

    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("link", { name: "Install on GitHub" })).toHaveAttribute(
      "href",
      "https://github.com/apps/x/installations/new",
    );
    expect(leavePage()).toBe(true);
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(vi.mocked(updateMCPServer).mock.calls).toEqual([
      ["tok", { server_id: "id-github", credentials: { client_id: "Iv1.abc", client_secret: "<SECRET>" } }],
    ]);
  });

  it("does not offer to install the new app when the admin saved another one", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    const reply = { client_id: "Iv1.abc", client_secret: "<SECRET>", html_url: "https://github.com/apps/x" };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(reply), { status: 201 })));
    const { onClose } = renderSetup(null, "?code=once&state=mine");
    await screen.findByLabelText("Client ID");
    fill("another-app", "<SECRET>");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "Install on GitHub" })).not.toBeInTheDocument();
  });

  it("fills the form when GitHub answers after the admin already opened it, and keeps the app when reopened", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    let answer = (_: Response) => {};
    vi.stubGlobal("fetch", () => new Promise<Response>((resolve) => (answer = resolve)));
    renderSetup("github", "?code=once&state=mine");
    expect(screen.getByLabelText("Client ID")).toHaveValue("");

    const reply = { client_id: "Iv1.abc", client_secret: "<SECRET>", html_url: "https://github.com/apps/x" };
    answer(new Response(JSON.stringify(reply), { status: 201 }));
    await waitFor(() => expect(screen.getByLabelText("Client ID")).toHaveValue("Iv1.abc"));
    await userEvent.keyboard("{Escape}");
    expect(await screen.findByLabelText("Client ID")).toHaveValue("Iv1.abc");
  });

  it("keeps the new app when the admin visits another page before GitHub answers, until it is saved", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    let answer = (_: Response) => {};
    const fetchMock = vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)));
    vi.stubGlobal("fetch", fetchMock);
    const { visitAnotherPage, comeBack } = renderSetup(null, "?code=once&state=mine");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    visitAnotherPage();
    const reply = { client_id: "Iv1.abc", client_secret: "<SECRET>", html_url: "https://github.com/apps/x" };
    expect(leavePage()).toBe(false);
    answer(new Response(JSON.stringify(reply), { status: 201 }));
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    expect(leavePage()).toBe(false);

    comeBack();
    expect(await screen.findByLabelText("Client ID")).toHaveValue("Iv1.abc");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("link", { name: "Install on GitHub" })).toBeInTheDocument();

    visitAnotherPage();
    expect(leavePage()).toBe(true);
    comeBack();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("says so and lets go of the new app when no GitHub server needs a client any more", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    const reply = { client_id: "Iv1.abc", client_secret: "<SECRET>", html_url: "https://github.com/apps/x" };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(reply), { status: 201 })));
    renderSetup(null, "?code=once&state=mine", [server("notion", { needs_oauth_client: null })]);
    expect(await screen.findByText(/No GitHub server is missing a client ID any more/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(leavePage()).toBe(true);
  });

  it("keeps the new GitHub App when another vendor's finished dialog is closed", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    const reply = { client_id: "Iv1.abc", client_secret: "<SECRET>", html_url: "https://github.com/apps/x" };
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(reply), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    const { onClose, visitAnotherPage, comeBack } = renderSetup("slack", "?code=once&state=mine");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalledOnce();

    visitAnotherPage();
    comeBack();
    await screen.findByRole("dialog");
    expect(leavePage()).toBe(false);
  });

  it("warns before the page is left while GitHub has not answered", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    const fetchMock = vi.fn(() => new Promise<Response>(() => {}));
    vi.stubGlobal("fetch", fetchMock);
    renderSetup(null, "?code=once&state=mine");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    expect(leavePage()).toBe(false);
  });

  it.each([
    ["every time while signed in", true, false, [false, false, false]],
    ["once after the session ends", true, true, [false, true, true]],
    ["every time where sign-in uses no cookie", false, false, [false, false, false]],
  ])("with an unsaved app, warns %s", async (_, hasCookie, endsSession, allowed) => {
    if (hasCookie) storeLoginToken("session");
    setSecureItem("litellm-github-app-state", "mine");
    const reply = { client_id: "Iv1.abc", client_secret: "<SECRET>", html_url: "https://github.com/apps/x" };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(reply), { status: 201 })));
    renderSetup(null, "?code=once&state=mine");
    await waitFor(() => expect(screen.getByLabelText("Client ID")).toHaveValue("Iv1.abc"));

    if (endsSession) clearTokenCookies();
    expect([leavePage(), leavePage(), leavePage()]).toEqual(allowed);

    if (hasCookie) storeLoginToken("signed in again from another tab");
    expect([leavePage(), leavePage()]).toEqual([false, false]);
  });

  it("cannot save another client until GitHub has answered, then can when GitHub refuses", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    let answer = (_: Response) => {};
    vi.stubGlobal("fetch", () => new Promise<Response>((resolve) => (answer = resolve)));
    renderSetup("github", "?code=once&state=mine");
    fill("another-app", "<SECRET>");
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeDisabled());

    answer(new Response("{}", { status: 404 }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    expect(screen.getByLabelText("Client ID")).toHaveValue("another-app");
  });

  it("still saves another vendor's client while GitHub has not answered", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    const fetchMock = vi.fn(() => new Promise<Response>(() => {}));
    vi.stubGlobal("fetch", fetchMock);
    renderSetup("google", "?code=once&state=mine");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    fill("google-client", "<SECRET>");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it.each([
    ["slack", "http://localhost:4000/callback", 1],
    ["slack", "https://gateway.example.com/callback", 0],
    ["microsoft", "http://gateway.example.com/callback", 1],
    ["microsoft", "http://localhost:4000/callback", 0],
    ["microsoft", "https://gateway.example.com/callback", 0],
    ["google", "http://gateway.example.com/callback", 0],
  ])("warns only when %s refuses %s", async (vendor, oauth_callback_url, warnings) => {
    vi.mocked(fetchDiscoverableMCPServers).mockResolvedValue({ servers: [], categories: [], oauth_callback_url });
    renderSetup(vendor);
    expect(await screen.findByText(oauth_callback_url)).toBeInTheDocument();
    expect(screen.queryAllByText(/accepts only an HTTPS callback URL/)).toHaveLength(warnings);
  });

  it("does not save a tenant ID that has its label pasted with it", async () => {
    renderSetup("microsoft");
    fill("client-1", "<SECRET>");
    fireEvent.change(screen.getByLabelText("Tenant ID"), { target: { value: "Tenant ID: contoso.example" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByLabelText("Tenant ID")).toBeInvalid();
    expect(updateMCPServer).not.toHaveBeenCalled();
  });

  it("signs Microsoft users in through the admin's tenant", async () => {
    const { onClose } = renderSetup("microsoft");
    expect(await screen.findByRole("link", { name: "Open the setup guide" })).toHaveAttribute(
      "href",
      "https://microsoft.example/setup",
    );
    expect(screen.getByRole("button", { name: "Copy script" })).toBeInTheDocument();
    fill("client-1", "<SECRET>");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tenant ID"), { target: { value: "contoso.example" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const saved = {
      server_id: "id-azure_devops",
      credentials: { client_id: "client-1", client_secret: "<SECRET>" },
      authorization_url: "https://login.microsoftonline.com/contoso.example/oauth2/v2.0/authorize",
      token_url: "https://login.microsoftonline.com/contoso.example/oauth2/v2.0/token",
    };
    expect(vi.mocked(updateMCPServer).mock.calls).toEqual([["tok", saved]]);
  });

  it.each([null, "someone-else"])("makes no call to GitHub when the stored state is %s", async (stored) => {
    if (stored) setSecureItem("litellm-github-app-state", stored);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderSetup(null, "?code=once&state=mine");
    await waitFor(() => expect(toast.error).toHaveBeenCalledOnce());
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("stops warning before the page is left once GitHub has refused the code", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 404 })));
    renderSetup(null, "?code=once&state=mine");
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(leavePage()).toBe(true);
  });

  it("saves nothing when GitHub refuses the code", async () => {
    setSecureItem("litellm-github-app-state", "mine");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 404 })));
    renderSetup(null, "?code=used&state=mine");
    await waitFor(() => expect(toast.error).toHaveBeenCalledOnce());
    expect(updateMCPServer).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
