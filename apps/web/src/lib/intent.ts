/**
 * Reads what the user typed into the analyst composer.
 *
 * This is deliberately simple and deterministic: it recognises a few request
 * forms and passes the company text to the API's resolver, which only accepts
 * exact symbol, alias or name matches. Anything that reads as a question
 * rather than a company goes to the AI analyst; which company it is about is
 * decided when it is asked (see `mentionedCompany`).
 */
export type Intent =
  | { kind: "empty" }
  | { kind: "help" }
  | { kind: "analyze"; company: string }
  | { kind: "prices"; company: string }
  | { kind: "valuation"; company: string }
  | { kind: "question"; text: string };

const MAX_COMPANY_LENGTH = 100; // the resolver's limit
export const MAX_QUESTION_LENGTH = 500; // the API's limit
const MAX_COMPANY_WORDS = 6;
const QUESTION_START =
  /^(?:what|what's|whats|why|how|when|which|who|is|are|was|were|should|can|could|would|will|does|do|did|explain|compare|describe|summari[sz]e|give|list|find|calculate|estimate|compute|predict|project)\b/i;
const QUESTION_TOPIC =
  /\b(?:outlook|performance|performing|intrinsic|worth|target|future|forecast|risks?|trends?|growth|undervalued|overvalued|cheap|expensive|buy|sell|hold|invest(?:ing|ment)?|dividends?|margins?|earnings|profits?|revenue|debt|versus|vs)\b/i;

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

/** Text left after a command that is not a company name but a question. */
function isQuestion(company: string): boolean {
  return (
    QUESTION_START.test(company) ||
    QUESTION_TOPIC.test(company) ||
    company.split(" ").length > MAX_COMPANY_WORDS
  );
}

function command(text: string): Intent {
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

export function parseIntent(input: string): Intent {
  const text = input.trim().replace(/\s+/g, " ");
  if (!text) return { kind: "empty" };
  if (HELP.test(text)) return { kind: "help" };
  const parsed = command(text);
  if ("company" in parsed && isQuestion(parsed.company)) {
    return { kind: "question", text: text.slice(0, MAX_QUESTION_LENGTH) };
  }
  return parsed;
}

interface Named {
  symbol: string;
  name: string;
}

/** The registered company a question names by symbol or full name, if exactly one. */
export function mentionedCompany(text: string, companies: readonly Named[]): string | null {
  const lower = text.toLowerCase();
  const words = new Set(lower.split(/[^a-z0-9]+/));
  const named = companies.filter(
    (c) => words.has(c.symbol.toLowerCase()) || lower.includes(c.name.toLowerCase()),
  );
  return named.length === 1 ? named[0]!.symbol : null;
}
