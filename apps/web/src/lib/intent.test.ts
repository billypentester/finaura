import { describe, expect, it } from "vitest";

import { MAX_QUESTION_LENGTH, mentionedCompany, parseIntent } from "./intent";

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

  it.each([
    "What is FFC's outlook?",
    "Is OGDC undervalued?",
    "how are EFERT's margins trending",
    "FFC dividends",
    "show me the future performance of PPL",
    "Compare the profit of FFC with EFERT",
    "What is the price of EFERT?",
    "Find the value from anywhere",
    "find the FFC intrinsic value from anywhere",
    "Calculate OGDC's fair value",
    "What is MARI worth",
  ])("reads %j as a question for the AI analyst", (input) => {
    expect(parseIntent(input)).toEqual({ kind: "question", text: input });
  });

  it("keeps a question within the API's limit", () => {
    const parsed = parseIntent(`why ${"x ".repeat(400)}`);
    expect(parsed.kind === "question" && parsed.text.length).toBe(MAX_QUESTION_LENGTH);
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

describe("mentionedCompany", () => {
  const companies = [
    { symbol: "FFC", name: "Fauji Fertilizer Company Limited" },
    { symbol: "EFERT", name: "Engro Fertilizers Limited" },
  ];

  it("finds a company by symbol, in any case, or by full name", () => {
    expect(mentionedCompany("What is ffc's outlook?", companies)).toBe("FFC");
    expect(mentionedCompany("Is Engro Fertilizers Limited cheap?", companies)).toBe("EFERT");
  });

  it("does not guess when none or several are named", () => {
    expect(mentionedCompany("What is the outlook?", companies)).toBeNull();
    expect(mentionedCompany("Compare FFC with EFERT", companies)).toBeNull();
    expect(mentionedCompany("Is FFCL cheap?", companies)).toBeNull();
  });
});
