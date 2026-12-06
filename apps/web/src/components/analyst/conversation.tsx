"use client";

import { type Dispatch, type ReactNode, type SetStateAction, createContext, useContext, useState } from "react";

import type { Intent } from "@/lib/intent";

export interface Message {
  id: string;
  text: string;
  intent: Intent;
  /** The company the message is about, as typed or resolved; null when unknown. */
  company: string | null;
}

interface Conversation {
  messages: Message[];
  setMessages: Dispatch<SetStateAction<Message[]>>;
  /** A company the conversation is about until a question names another. */
  focus: string | null;
  setFocus: Dispatch<SetStateAction<string | null>>;
}

const ConversationContext = createContext<Conversation | null>(null);

function useConversationState(): Conversation {
  const [messages, setMessages] = useState<Message[]>([]);
  const [focus, setFocus] = useState<string | null>(null);
  return { messages, setMessages, focus, setFocus };
}

/**
 * Keeps the analyst conversation while moving between pages of the
 * workspace (it lives in the layout); a reload starts afresh, and questions
 * are never asked again on their own.
 */
export function ConversationProvider({ children }: { children: ReactNode }) {
  return <ConversationContext value={useConversationState()}>{children}</ConversationContext>;
}

/** The workspace's conversation, or one local to the caller outside a provider. */
export function useConversation(): Conversation {
  const shared = useContext(ConversationContext);
  const local = useConversationState();
  return shared ?? local;
}
