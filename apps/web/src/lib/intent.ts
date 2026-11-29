/**
 * Reads what the user typed into the analyst composer.
 *
 * This is deliberately simple and deterministic: it recognises a few request
 * forms and passes the company text to the API's resolver, which only accepts
 * exact symbol, alias or name matches. Free-form questions need the AI
 * analyst, which is not built yet.
 */
export type Intent =
  | { kind: "empty" }
  | { kind: "help" }
  | { kind: "analyze"; company: string }
  | { kind: "prices"; company: string }
  | { kind: "valuation"; company: string };

const MAX_COMPANY_LENGTH = 100; // the resolver's limit

const HELP = /^(help|\?|what can you do\??|commands)$/i;
const PRICE_PREFIX = /^(?:(?:share\s+)?prices?|quote|chart)\s+(?:(?:of|for)\s+)?/i;
const PRICE_SUFFIX = /\s+(?:share\s+)?(?:prices?|quote|chart)$/i;
const VALUATION_PREFIX = /^(?:valu(?:e|ation)|fair\s+value)\s+(?:(?:of|for)\s+)?/i;
const VALUATION_SUFFIX = /\s+(?:valuation|fair\s+value)$/i;
const ANALYZE_PREFIX =
  /^(?:analy[sz]e|analysis\s+(?:of|for)|research|report\s+(?:on|for)|show(?:\s+me)?|tell\s+me\s+about|look\s+at)\s+/i;
const FILLER_SUFFIX = /\s+(?:stock|shares?|company|ltd\.?|limited)$/i;

function clean(text: string): string {
  return text
    .replace(/[?.!]+$/, "")
    .replace(FILLER_SUFFIX, "")
    .trim()
    .slice(0, MAX_COMPANY_LENGTH);
}

export function parseIntent(input: string): Intent {
  const text = input.trim().replace(/\s+/g, " ");
  if (!text) return { kind: "empty" };
  if (HELP.test(text)) return { kind: "help" };

  const withoutVerb = text.replace(ANALYZE_PREFIX, "");
  if (VALUATION_PREFIX.test(withoutVerb)) {
    return { kind: "valuation", company: clean(withoutVerb.replace(VALUATION_PREFIX, "")) };
  }
  if (VALUATION_SUFFIX.test(withoutVerb)) {
    return { kind: "valuation", company: clean(withoutVerb.replace(VALUATION_SUFFIX, "")) };
  }
  if (PRICE_PREFIX.test(withoutVerb)) {
    return { kind: "prices", company: clean(withoutVerb.replace(PRICE_PREFIX, "")) };
  }
  if (PRICE_SUFFIX.test(withoutVerb)) {
    return { kind: "prices", company: clean(withoutVerb.replace(PRICE_SUFFIX, "")) };
  }
  const company = clean(withoutVerb);
  return company ? { kind: "analyze", company } : { kind: "empty" };
}
