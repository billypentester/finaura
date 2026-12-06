"use client";

import type { ChatAnswer, ChatEvent, ChatQuestion, FigureCheck } from "@finura/shared-types";
import { experimental_streamedQuery as streamedQuery, useQuery } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";

import { Loading } from "@/components/loading";
import { QueryError } from "@/components/query-error";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError, apiPostStream } from "@/lib/api-client";
import { resolveCompany, useCompanies } from "@/lib/queries";

import type { Ask } from "./analyst-replies";

// The whole answer, reasoning included: seconds on Gemini, minutes for a local
// model on a CPU. The API gives up sooner when the model stalls
// (FINURA_LLM_TIMEOUT_SECONDS between chunks).
const ANSWER_TIMEOUT_MS = 30 * 60_000;

type Step = ChatEvent | { type: "unknown"; query: string };

interface Reply {
  unknown: string | null;
  thinking: string;
  answer: string;
  done: ChatAnswer | null;
}

const NO_REPLY: Reply = { unknown: null, thinking: "", answer: "", done: null };

async function* steps(company: string, question: string, signal: AbortSignal): AsyncGenerator<Step> {
  const resolution = await resolveCompany(company, signal);
  if (resolution.status !== "resolved" || !resolution.company) {
    yield { type: "unknown", query: company };
    return;
  }
  const body: ChatQuestion = { question };
  const path = `/companies/${encodeURIComponent(resolution.company.symbol)}/chat`;
  for await (const event of apiPostStream<ChatEvent>(path, { body, signal, timeoutMs: ANSWER_TIMEOUT_MS })) {
    if (event.type === "error") {
      throw new ApiError(event.error.message, event.error.code, null, event.error.request_id);
    }
    yield event;
  }
}

function reduce(reply: Reply, step: Step): Reply {
  switch (step.type) {
    case "unknown":
      return { ...reply, unknown: step.query };
    case "thinking":
      return { ...reply, thinking: reply.thinking + step.text };
    case "answer":
      return { ...reply, answer: reply.answer + step.text };
    case "done":
      return { ...reply, done: step.answer };
    case "error":
      return reply; // thrown by `steps`
  }
}

function words(text: string): number {
  return text.split(/\s+/).filter(Boolean).length;
}

function WhichCompany({ question, onAsk }: { question: string; onAsk: Ask }) {
  const companies = useCompanies();
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p>Which company is this about? Name it by symbol, for example &ldquo;What is FFC&apos;s outlook?&rdquo;</p>
      {companies.data?.items.length ? (
        <div className="flex flex-wrap gap-2">
          {companies.data.items.map((c) => (
            <Button key={c.id} variant="outline" size="sm" onClick={() => onAsk(`${question} (${c.symbol})`)}>
              {c.symbol}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Figures the check found in Finura's data, but attached to another line than the answer says. */
function isMisattributed(check: FigureCheck): boolean {
  return check.issue !== "unsupported" && check.issue !== "from_question";
}

function AnswerView({ answer }: { answer: ChatAnswer }) {
  const misattributed = answer.figure_checks.filter(isMisattributed);
  const fromQuestion = answer.figure_checks.filter((check) => check.issue === "from_question");
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="text-[0.9375rem] leading-relaxed whitespace-pre-wrap">{answer.answer}</p>
      {answer.truncated ? (
        <p className="text-warning">The answer reached the model&apos;s length limit and may be cut short.</p>
      ) : null}
      {answer.unsupported_figures.length ? (
        <Alert variant="warning">
          <TriangleAlert />
          <AlertTitle>Figures Finura could not check</AlertTitle>
          <AlertDescription>
            <p>
              {answer.unsupported_figures.join(", ")}: not in Finura&apos;s data for {answer.symbol}. The model may have
              worked them out or made them up; check them before relying on them.
            </p>
          </AlertDescription>
        </Alert>
      ) : null}
      {misattributed.length ? (
        <Alert variant="warning">
          <TriangleAlert />
          <AlertTitle>Figures that may be attached to the wrong line</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-5">
              {misattributed.map((check) => (
                <li key={`${check.figure}-${check.issue}`}>{check.message}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      ) : null}
      {fromQuestion.length ? (
        <p className="rounded-md border border-info/20 bg-info-soft px-3 py-2 text-foreground">
          From your question, not checked against Finura&apos;s data:{" "}
          {fromQuestion.map((check) => check.figure).join(", ")}.
        </p>
      ) : null}
      <footer className="flex flex-col gap-2 border-t pt-3 text-xs text-muted-foreground">
        <p>
          Written by {answer.model} from {answer.symbol}&apos;s {answer.statement_scope} brief. [3p] marks third-party
          figures, [prov] provisional ones. {answer.disclaimer}
        </p>
        <details className="group">
          <summary className="w-fit cursor-pointer font-medium hover:text-foreground">What the model was given</summary>
          <pre className="mt-2 max-h-80 overflow-auto rounded-md border bg-muted/50 p-3 font-mono leading-relaxed whitespace-pre-wrap text-foreground">
            {answer.facts}
          </pre>
        </details>
      </footer>
    </div>
  );
}

function Reasoning({ text, open }: { text: string; open: boolean }) {
  if (!text) return null;
  return (
    <details className="text-xs" open={open}>
      <summary className="w-fit cursor-pointer font-medium text-muted-foreground hover:text-foreground">
        Reasoning ({words(text)} words)
      </summary>
      <p className="mt-2 max-h-60 overflow-auto border-l-2 pl-3 whitespace-pre-wrap text-muted-foreground">{text}</p>
    </details>
  );
}

function Answer({ messageId, question, company }: { messageId: string; question: string; company: string }) {
  const result = useQuery({
    // One answer per message: asking again creates a new message.
    queryKey: ["question", messageId],
    queryFn: streamedQuery({
      streamFn: ({ signal }) => steps(company, question, signal),
      reducer: reduce,
      initialValue: NO_REPLY,
    }),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });

  const reply = result.data ?? NO_REPLY;
  if (reply.unknown !== null) {
    return <p className="text-sm">No registered company matches &ldquo;{reply.unknown}&rdquo;.</p>;
  }
  if (reply.done) {
    return (
      <div className="flex flex-col gap-3">
        <AnswerView answer={reply.done} />
        <Reasoning text={reply.thinking} open={false} />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-3 text-sm">
      {reply.answer ? <p className="text-[0.9375rem] leading-relaxed whitespace-pre-wrap">{reply.answer}</p> : null}
      {result.isError ? (
        <QueryError error={result.error} title="The analyst could not answer" />
      ) : (
        <Loading
          label={
            reply.answer
              ? "Writing…"
              : reply.thinking
                ? `Thinking about ${company}'s figures…`
                : `The analyst is reading ${company}'s figures…`
          }
        />
      )}
      <Reasoning text={reply.thinking} open={!reply.answer} />
    </div>
  );
}

/** A question for the AI analyst, about `company` (null when it is not known). */
export function QuestionReply({
  messageId,
  question,
  company,
  onAsk,
}: {
  messageId: string;
  question: string;
  company: string | null;
  onAsk: Ask;
}) {
  if (company === null) return <WhichCompany question={question} onAsk={onAsk} />;
  return <Answer messageId={messageId} question={question} company={company} />;
}
