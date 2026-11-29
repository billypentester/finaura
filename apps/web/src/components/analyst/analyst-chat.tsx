"use client";

import { SendHorizontal } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { type Intent, parseIntent } from "@/lib/intent";

import { AnalysisReply, EXAMPLES, HelpReply, PricesReply, ValuationReply } from "./analyst-replies";

interface Message {
  id: string;
  text: string;
  intent: Intent;
}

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
  }
}

/**
 * The research conversation. Replies are built from the API's verified data
 * and calculations; the conversation itself is kept only in this browser tab.
 */
export function AnalystChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const latestRef = useRef<HTMLLIElement>(null);

  useEffect(() => {
    latestRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [messages.length]);

  function ask(text: string) {
    const trimmed = text.trim();
    if (!trimmed) return;
    setMessages((current) => [...current, { id: crypto.randomUUID(), text: trimmed, intent: parseIntent(trimmed) }]);
    setDraft("");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    ask(draft);
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      ask(draft);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-4">
      <ol className="flex flex-1 flex-col gap-4" aria-label="Conversation" aria-live="polite">
        {messages.length === 0 ? (
          <li className="flex flex-col gap-3 py-8">
            <h1 className="text-2xl font-semibold tracking-tight">What would you like to research?</h1>
            <p className="text-sm text-muted-foreground">
              Ask about a PSX-listed company. Answers come from verified financial facts, stored prices and
              deterministic calculations, with sources you can open.
            </p>
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((example) => (
                <Button key={example} variant="outline" size="sm" onClick={() => ask(example)}>
                  {example}
                </Button>
              ))}
            </div>
          </li>
        ) : null}
        {messages.map((message, index) => (
          <li
            key={message.id}
            ref={index === messages.length - 1 ? latestRef : undefined}
            className="flex scroll-mt-4 flex-col gap-3"
          >
            <p className="max-w-[80%] self-end rounded-2xl bg-primary px-3 py-2 text-sm text-primary-foreground">
              {message.text}
            </p>
            <Card>
              <CardContent>
                <Reply message={message} onAsk={ask} />
              </CardContent>
            </Card>
          </li>
        ))}
      </ol>
      <form onSubmit={submit} className="sticky bottom-0 flex items-end gap-2 bg-background pt-2 pb-4">
        <Textarea
          aria-label="Ask the analyst"
          placeholder="Analyze FFC"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={submitOnEnter}
          rows={1}
          maxLength={500}
          className="min-h-9"
        />
        <Button type="submit" size="icon-lg" aria-label="Send" disabled={!draft.trim()}>
          <SendHorizontal />
        </Button>
      </form>
    </div>
  );
}
