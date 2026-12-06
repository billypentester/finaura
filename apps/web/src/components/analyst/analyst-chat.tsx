"use client";

import type { CompanyPage } from "@finura/shared-types";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUp, ChartLine, MessageSquareText, Plus, Scale, Sparkles, X } from "lucide-react";
import { type FormEvent, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { type Intent, MAX_QUESTION_LENGTH, mentionedCompany, parseIntent } from "@/lib/intent";
import { queryKeys, useCompanies } from "@/lib/queries";

import { AnalysisReply, HelpReply, PricesReply, ValuationReply } from "./analyst-replies";
import { type Message, useConversation } from "./conversation";
import { QuestionReply } from "./question-reply";

function companyOf(intent: Intent): string | null {
  return "company" in intent ? intent.company : null;
}

/** The company the conversation was last about, for questions that do not name one. */
function latestCompany(messages: readonly Message[]): string | null {
  return messages.findLast((m) => m.company !== null)?.company ?? null;
}

const REPLY_LABELS: Record<Intent["kind"], string> = {
  help: "Help",
  empty: "Help",
  analyze: "Analysis · verified data and calculations",
  prices: "Prices · stored market data",
  valuation: "Valuation · deterministic calculations",
  question: "AI analyst · explains the company brief",
};

function Reply({ message, onAsk }: { message: Message; onAsk: (text: string) => void }) {
  const { intent } = message;
  switch (intent.kind) {
    case "help":
    case "empty":
      return <HelpReply onAsk={onAsk} />;
    case "analyze":
      return <AnalysisReply messageId={message.id} company={intent.company} onAsk={onAsk} />;
    case "prices":
      return <PricesReply company={intent.company} onAsk={onAsk} />;
    case "valuation":
      return <ValuationReply messageId={message.id} company={intent.company} onAsk={onAsk} />;
    case "question":
      return <QuestionReply messageId={message.id} question={intent.text} company={message.company} onAsk={onAsk} />;
  }
}

const SUGGESTIONS: {
  icon: ReactNode;
  title: string;
  description: string;
  prompt: (symbol: string) => string;
}[] = [
  {
    icon: <ChartLine aria-hidden />,
    title: "Analyze a company",
    description: "Price, ratios from verified facts, and what is still missing.",
    prompt: (symbol) => `Analyze ${symbol}`,
  },
  {
    icon: <MessageSquareText aria-hidden />,
    title: "Check the price",
    description: "The latest close and the recent price history.",
    prompt: (symbol) => `Price of ${symbol}`,
  },
  {
    icon: <Scale aria-hidden />,
    title: "Value it",
    description: "Multiples at the latest price, and your latest model run.",
    prompt: (symbol) => `Value ${symbol}`,
  },
  {
    icon: <Sparkles aria-hidden />,
    title: "Ask the AI analyst",
    description: "Explains the company's brief; figures Finura cannot check are flagged.",
    prompt: (symbol) => `What is ${symbol}'s outlook?`,
  },
];

// The symbols the examples use until the registered companies load.
const EXAMPLE_SYMBOLS = ["FFC", "EFERT", "OGDC", "FFC"];

function Welcome({ onAsk, focus }: { onAsk: (text: string) => void; focus: string | null }) {
  const companies = useCompanies();
  const symbols = companies.data?.items.map((c) => c.symbol) ?? [];
  const symbolFor = (i: number) =>
    focus ?? (symbols.length ? symbols[i % symbols.length] : EXAMPLE_SYMBOLS[i]) ?? "FFC";
  return (
    <li className="flex flex-col gap-8 py-6 sm:py-12">
      <div className="flex flex-col gap-2">
        <div className="eyebrow">Analyst</div>
        <h1 className="font-editorial text-3xl leading-tight sm:text-4xl">
          {focus ? `What would you like to know about ${focus}?` : "What would you like to research?"}
        </h1>
        <p className="max-w-prose text-sm text-muted-foreground">
          Ask about a PSX-listed company. Answers come from verified financial facts, stored prices and deterministic
          calculations, with sources you can open.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {SUGGESTIONS.map((s, i) => {
          const prompt = s.prompt(symbolFor(i));
          return (
            <button
              key={s.title}
              type="button"
              onClick={() => onAsk(prompt)}
              className="group flex flex-col gap-2 rounded-lg border bg-card p-4 text-left transition-colors hover:border-foreground/25 hover:bg-accent/40 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
            >
              <span className="flex items-center gap-2 text-sm font-medium [&_svg]:size-4 [&_svg]:text-muted-foreground">
                {s.icon}
                {s.title}
              </span>
              <span className="text-xs text-muted-foreground">{s.description}</span>
              <span className="mt-1 w-fit rounded-md bg-muted px-2 py-1 text-xs font-medium group-hover:bg-background">
                {prompt}
              </span>
            </button>
          );
        })}
      </div>
      {symbols.length ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">Or analyze</span>
          {companies.data?.items.map((c) => (
            <Button key={c.id} variant="outline" size="sm" onClick={() => onAsk(`Analyze ${c.symbol}`)} title={c.name}>
              {c.symbol}
            </Button>
          ))}
          <Button variant="ghost" size="sm" onClick={() => onAsk("help")}>
            What can you do?
          </Button>
        </div>
      ) : null}
    </li>
  );
}

function Composer({
  onAsk,
  focus,
  onClearFocus,
}: {
  onAsk: (text: string) => void;
  focus: string | null;
  onClearFocus: () => void;
}) {
  const [draft, setDraft] = useState("");

  function send() {
    if (!draft.trim()) return;
    onAsk(draft);
    setDraft("");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    send();
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send();
    }
  }

  const remaining = MAX_QUESTION_LENGTH - draft.length;
  return (
    <form
      onSubmit={submit}
      className="sticky bottom-0 bg-gradient-to-t from-background from-70% to-transparent pt-6 pb-4"
    >
      {focus ? (
        <p className="mb-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          Questions are about <span className="font-semibold text-foreground">{focus}</span> unless they name another
          company.
          <Button type="button" variant="ghost" size="xs" onClick={onClearFocus}>
            <X data-icon="inline-start" />
            Clear
          </Button>
        </p>
      ) : null}
      <div className="flex flex-col rounded-xl border bg-card shadow-sm transition-shadow focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/30">
        <textarea
          aria-label="Ask the analyst"
          placeholder={
            focus
              ? `Ask about ${focus}, e.g. “What are the risks?” or “Value ${focus}”`
              : "Ask about a company, e.g. “Analyze FFC” or “What are OGDC's risks?”"
          }
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={submitOnEnter}
          rows={1}
          maxLength={MAX_QUESTION_LENGTH}
          className="field-sizing-content max-h-48 min-h-12 w-full resize-none bg-transparent px-4 pt-3 pb-1 text-sm outline-none placeholder:text-muted-foreground"
        />
        <div className="flex items-center justify-between gap-2 px-3 pb-2">
          <span className="hidden text-xs text-muted-foreground sm:inline">
            <kbd className="font-sans">Enter</kbd> to send · <kbd className="font-sans">Shift</kbd>+
            <kbd className="font-sans">Enter</kbd> for a new line
          </span>
          <span className="ml-auto flex items-center gap-3">
            {remaining <= 100 ? (
              <span className={remaining <= 20 ? "text-xs text-warning tabular-nums" : "text-xs text-muted-foreground tabular-nums"}>
                {remaining} left
              </span>
            ) : null}
            <Button type="submit" size="icon-sm" aria-label="Send" disabled={!draft.trim()}>
              <ArrowUp />
            </Button>
          </span>
        </div>
      </div>
      <p className="mt-2 text-center text-[0.6875rem] text-muted-foreground">
        Research aid, not investment advice. AI answers flag figures Finura cannot check.
      </p>
    </form>
  );
}

/**
 * The research conversation. Commands are answered from the API's verified
 * data and calculations, questions by the AI analyst from the company brief;
 * the conversation itself is kept only in this browser tab.
 */
export function AnalystChat({ initialFocus = null }: { initialFocus?: string | null }) {
  const { messages, setMessages, focus, setFocus } = useConversation();
  // A company report's "Ask the analyst" focuses the conversation on that company.
  useEffect(() => {
    if (initialFocus) setFocus(initialFocus);
  }, [initialFocus, setFocus]);
  const queryClient = useQueryClient();
  // Keeps the company list loaded and cached for `ask` for as long as the conversation is open.
  useCompanies();
  const latestRef = useRef<HTMLLIElement>(null);

  useEffect(() => {
    latestRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [messages.length]);

  function ask(text: string) {
    const trimmed = text.trim();
    if (!trimmed) return;
    const intent = parseIntent(trimmed);
    // From the cache at the moment of asking: this component does not re-render when the list loads.
    const companies = queryClient.getQueryData<CompanyPage>(queryKeys.companies)?.items ?? [];
    setMessages((current) => {
      const company =
        intent.kind === "question"
          ? (mentionedCompany(intent.text, companies) ?? latestCompany(current) ?? focus)
          : companyOf(intent);
      return [...current, { id: crypto.randomUUID(), text: trimmed, intent, company }];
    });
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col">
      {messages.length ? (
        <div className="flex justify-end pb-2">
          <Button variant="ghost" size="sm" onClick={() => setMessages([])}>
            <Plus data-icon="inline-start" />
            New conversation
          </Button>
        </div>
      ) : null}
      <ol className="flex flex-1 flex-col gap-8" aria-label="Conversation" aria-live="polite">
        {messages.length === 0 ? <Welcome onAsk={ask} focus={focus} /> : null}
        {messages.map((message, index) => (
          <li
            key={message.id}
            ref={index === messages.length - 1 ? latestRef : undefined}
            className="flex scroll-mt-6 flex-col gap-3"
          >
            <p className="max-w-[85%] self-end rounded-2xl rounded-br-md bg-secondary px-4 py-2 text-sm whitespace-pre-wrap">
              {message.text}
            </p>
            <article aria-label="Reply" className="flex flex-col gap-2">
              <header className="flex items-center gap-2">
                <span aria-hidden className="flex size-6 items-center justify-center rounded-full bg-primary font-editorial text-xs text-primary-foreground">
                  F
                </span>
                <span className="text-xs text-muted-foreground">{REPLY_LABELS[message.intent.kind]}</span>
              </header>
              <div className="rounded-xl border bg-card p-4 sm:p-5">
                <Reply message={message} onAsk={ask} />
              </div>
            </article>
          </li>
        ))}
      </ol>
      <Composer onAsk={ask} focus={focus} onClearFocus={() => setFocus(null)} />
    </div>
  );
}
