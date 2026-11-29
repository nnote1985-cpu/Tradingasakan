-- System-test bot (docs/systest-bot-plan.md): decisions of bots that decide more than once a day, one row
-- per strategy book per closed bar (e.g. every 15 minutes). The daily table trading.exec_strategy_decisions
-- is keyed by date and stays as it is for the daily bots. Same columns plus the price the order was planned
-- at, so slippage can be measured. Private like the rest of `trading`: RLS on, service_role only.
create table trading.exec_period_decisions (
  account        text not null,
  book           text not null,
  rules_version  text not null,
  period_start   timestamptz not null,              -- open time of the closed bar the decision used
  weight         numeric(10, 6),
  previous_weight numeric(10, 6),
  action         text not null check (action in ('OPEN', 'REBALANCE', 'HOLD', 'NO_DECISION')),
  notes          text not null,
  inputs         jsonb not null,
  inputs_sha256  text not null,
  data_ready_at  timestamptz not null,
  decided_at     timestamptz not null,
  attempts       int not null default 0 check (attempts >= 0),
  client_order_id text,
  -- the Testnet quote when the last attempt was planned: what a MARKET fill is compared with
  planned_price  numeric(38, 18) check (planned_price > 0),
  quote_bid      numeric(38, 18) check (quote_bid > 0),
  quote_ask      numeric(38, 18) check (quote_ask > 0),
  executed_at    timestamptz,
  outcome        text,
  primary key (account, book, period_start)
);
create index on trading.exec_period_decisions (account, book, period_start desc);

grant select, insert, update on trading.exec_period_decisions to service_role;
alter table trading.exec_period_decisions enable row level security;
