import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { statement } from "@/test/fixtures";

import { StatementTable } from "./statement-table";

describe("StatementTable", () => {
  afterEach(cleanup);

  it("marks third-party figures and explains them on selection", () => {
    render(<StatementTable statement={statement()} />);
    expect(screen.getByText("FY2025")).toBeDefined();
    expect(screen.getByRole("button", { name: "483,810.0m" }).getAttribute("title")).toBe("Verified fact");

    const vendor = screen.getByRole("button", { name: /411,250\.0m/ });
    expect(vendor.getAttribute("title")).toBe("PSX Terminal figure, not verified");
    fireEvent.click(vendor);
    const details = screen.getByRole("region", { name: "Third-party figure" });
    expect(details.textContent).toContain("Not verified");
    expect(details.textContent).toContain("not confirmed yet"); // the vendor's scope is unknown
    expect(screen.getByRole("link", { name: "PSX Terminal" }).getAttribute("href")).toBe("https://vendor.example/FFC");

    fireEvent.click(vendor); // a second click closes it
    expect(screen.queryByRole("region", { name: "Third-party figure" })).toBeNull();
  });

  it("keeps every template line, with gaps shown as dashes", () => {
    render(<StatementTable statement={statement()} />);
    const row = screen.getByText("Profit after tax").closest("tr");
    expect(row?.textContent).toBe("Profit after tax——");
  });

  it("says so when no period has any figure", () => {
    render(<StatementTable statement={statement({ columns: [] })} />);
    expect(screen.getByText(/No figures for these periods yet/)).toBeDefined();
  });
});
