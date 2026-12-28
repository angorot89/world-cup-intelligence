import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { LoginForm } from "@/features/auth/login-form";

const navigation = vi.hoisted(() => ({
  replace: vi.fn(),
  refresh: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => navigation,
}));

describe("LoginForm", () => {
  beforeEach(() => {
    navigation.replace.mockReset();
    navigation.refresh.mockReset();
    vi.unstubAllGlobals();
  });

  test("shows accessible validation errors without sending a request", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    render(<LoginForm />);
    await user.type(screen.getByLabelText("Email address"), "invalid");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByText("Enter a valid email address."),
    ).toBeVisible();
    expect(
      screen.getByText("Password must contain at least 8 characters."),
    ).toBeVisible();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("submits valid credentials and follows the safe redirect", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ user: { id: "verified-by-backend" } }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<LoginForm redirectTo="/admin" />);
    await user.type(
      screen.getByLabelText("Email address"),
      "admin@example.test",
    );
    await user.type(screen.getByLabelText("Password"), "valid-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/auth/login",
        expect.objectContaining({ method: "POST" }),
      );
    });
    expect(navigation.replace).toHaveBeenCalledWith("/admin");
    expect(navigation.refresh).toHaveBeenCalledOnce();
  });

  test("shows the safe detail from a structured backend problem", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            type: "about:blank",
            title: "Authentication required",
            status: 401,
            detail: "The email or password is incorrect",
            instance: "/api/v1/auth/login",
            code: "authentication_required",
            requestId: "request-1",
            errors: [],
            metadata: {},
          }),
          {
            status: 401,
            headers: { "content-type": "application/problem+json" },
          },
        ),
      ),
    );

    render(<LoginForm />);
    await user.type(
      screen.getByLabelText("Email address"),
      "admin@example.test",
    );
    await user.type(screen.getByLabelText("Password"), "valid-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByText("The email or password is incorrect"),
    ).toBeVisible();
    expect(navigation.replace).not.toHaveBeenCalled();
  });
});
