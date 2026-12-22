/** The parts of the API's answers that the pages use. schemas/openapi.json has all of them. */

import type { Verdict } from "../components/Answer.tsx";

export type ErrorReply = { error: { message: string; fields: string[] } };

export type Decision = {
  decision_id: string;
  decision: Verdict;
  risk_score: number | null;
  amount_shown: string;
  reasons: { text: string }[];
  decided_at: string;
};

/** What the agent asked for. All of it is somebody else's text. */
export type Asked = {
  payee?: string;
  payee_name?: string | null;
  resource?: string | null;
  task?: string | null;
};

export type Held = {
  question_id: string;
  decision: Decision;
  agent: string;
  request: Asked;
  answer_by: string;
  waiting: number;
  if_yes: string;
  if_no: string;
};

export type PastDecision = {
  decision: Decision;
  agent: string;
  request: Asked;
  money: "held" | "spent" | "released" | null;
};

export type Review = { decision: Decision; agent: string; request: Asked };

export type Agent = { agent: string; keys: { key_id: string; made_by: string; made_at: string }[] };

type Range = { low: string; middle: string; high: string };

export type BudgetForecast = {
  applies_to: "owner" | "agent" | "parent_agent";
  agent: string | null;
  window_hours: number;
  limit: string;
  left: string;
  chance_next_day: number;
  likely_at: string | null;
};

export type Forecast = {
  agent: string;
  own_days: number;
  next_hour: Range | null;
  next_day: Range | null;
  next_30_days: Range | null;
  budgets: BudgetForecast[];
};

export type Budget = {
  agent: string;
  currency: string;
  per_payment: string | null;
  lines: {
    applies_to: BudgetForecast["applies_to"];
    window_hours: number;
    limit: string;
    left: string;
  }[];
  most_it_could_lose_in_24_hours: string;
};

export type Warning = { warning_id: string; agent: string | null; text: string; at: string };

export type Stop = { kind: "all" | "agent" | "payee"; target: string };

export type Policy = { version: number; text: string };
