import { afterEach, describe, expect, it, vi } from "vitest";

const setCookie = vi.fn();
const deleteCookie = vi.fn();
const redirect = vi.fn((to: string) => {
  throw new Error(`redirect:${to}`);
});
vi.mock("next/headers", () => ({
  cookies: async () => ({ set: setCookie, delete: deleteCookie }),
  headers: async () => new Headers({ "x-forwarded-proto": "http" }),
}));
vi.mock("next/navigation", () => ({ redirect }));

const { signIn, signOut } = await import("./actions");

function form(token: string, next?: string): FormData {
  const data = new FormData();
  data.set("token", token);
  if (next !== undefined) data.set("next", next);
  return data;
}

describe("signIn", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("checks the token with the API, then stores it in an httpOnly strict cookie", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{"name":"bilal","roles":[]}', { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(signIn({ error: null }, form(" tok ", "/companies/FFC"))).rejects.toThrow("redirect:/companies/FFC");
    expect(fetchMock.mock.calls[0]?.[0]).toBe("http://localhost:8000/api/v1/me");
    expect((fetchMock.mock.calls[0]?.[1] as RequestInit).headers).toMatchObject({ Authorization: "Bearer tok" });
    expect(setCookie).toHaveBeenCalledWith(
      "finura_session",
      "tok",
      expect.objectContaining({ httpOnly: true, sameSite: "strict", secure: false, path: "/" }),
    );
  });

  it.each(["//evil.example", "https://evil.example", "evil"])("never redirects off-site (%s)", async (next) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 200 })));
    await expect(signIn({ error: null }, form("tok", next))).rejects.toThrow("redirect:/");
    expect(redirect).toHaveBeenCalledWith("/");
  });

  it("rejects a token the API does not accept, without storing it", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 401 })));
    await expect(signIn({ error: null }, form("wrong"))).resolves.toEqual({
      error: "That token was not accepted by the Finura API.",
    });
    expect(setCookie).not.toHaveBeenCalled();
  });

  it("reports an unreachable API and an empty token", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("ECONNREFUSED")));
    expect((await signIn({ error: null }, form("tok"))).error).toMatch(/could not reach the Finura API/);
    expect((await signIn({ error: null }, form("   "))).error).toBe("Enter your API token.");
  });

  it("signs out by deleting the cookie", async () => {
    await expect(signOut()).rejects.toThrow("redirect:/sign-in");
    expect(deleteCookie).toHaveBeenCalledWith("finura_session");
  });
});
