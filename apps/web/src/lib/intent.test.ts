import { describe, expect, it } from "vitest";

import { parseIntent } from "./intent";

describe("parseIntent", () => {
  it.each([
    ["Analyze FFC", "FFC"],
    ["analyse  ffc", "ffc"],
    ["FFC", "FFC"],
    ["Fauji Fertilizer Company Limited", "Fauji Fertilizer Company"],
    ["tell me about EFERT?", "EFERT"],
    ["Analysis of FFC stock", "FFC"],
  ])("reads %j as an analysis of %j", (input, company) => {
    expect(parseIntent(input)).toEqual({ kind: "analyze", company });
  });

  it.each([
    ["price FFC", "FFC"],
    ["Share price of EFERT", "EFERT"],
    ["FFC price", "FFC"],
    ["analyze FFC prices", "FFC"],
    ["chart for FFC", "FFC"],
  ])("reads %j as prices for %j", (input, company) => {
    expect(parseIntent(input)).toEqual({ kind: "prices", company });
  });

  it.each([
    ["Value FFC", "FFC"],
    ["valuation of EFERT", "EFERT"],
    ["FFC valuation", "FFC"],
    ["fair value for OGDC?", "OGDC"],
    ["show me FFC valuation", "FFC"],
  ])("reads %j as a valuation of %j", (input, company) => {
    expect(parseIntent(input)).toEqual({ kind: "valuation", company });
  });

  it("recognises help and empty input", () => {
    expect(parseIntent("help")).toEqual({ kind: "help" });
    expect(parseIntent("   ")).toEqual({ kind: "empty" });
    expect(parseIntent("analyze ?")).toEqual({ kind: "empty" });
  });

  it("keeps the company text within the resolver's limit", () => {
    const parsed = parseIntent(`analyze ${"x".repeat(300)}`);
    expect(parsed.kind === "analyze" && parsed.company.length).toBe(100);
  });
});
