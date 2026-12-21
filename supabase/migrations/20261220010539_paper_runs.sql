-- Paper books opened from a finished backtest run (docs/paper-runs-plan.md). Separate from the existing
-- paper books (paper.*, the trading ledger mirror) and from every trading table: only the paper runner
-- (trading.paper_runs.runner, no exchange keys) and the API write here.
-- A book copies the run's frozen spec; bars are stored once as first seen; events and daily marks are
-- append-only and keyed so a restarted runner cannot duplicate them. Private: RLS on, service_role only.
create table trading.paper_runs (
  paper_id        uuid primary key,
  request_id      uuid not null unique,
  created_by      uuid not null,
  created_at      timestamptz not null default now(),
  name            text not null check (length(name) between 1 and 120),
  source_run_id   uuid not null references trading.backtest_runs (run_id) on delete restrict,
  profile_id      uuid not null,
  revision        integer not null,
  profile_hash    text not null check (profile_hash ~ '^[0-9a-f]{64}$'),
  spec            jsonb not null check (spec ->> 'profile_hash' = profile_hash and (spec ->> 'revision')::int = revision),
  spec_hash       text not null check (spec_hash ~ '^[0-9a-f]{64}$'),
  engine_version  text not null,
  start_at        timestamptz not null check (start_at = date_trunc('day', start_at at time zone 'UTC') at time zone 'UTC'),
  initial_cash    double precision not null check (initial_cash between 100 and 10000000),
  status          text not null default 'running' check (status in ('running', 'stopped', 'diverged')),
  stopped_at      timestamptz,
  stop_reason     text check (length(stop_reason) <= 4000),
  last_end        timestamptz,            -- bars closed by this time have been stepped
  last_step_at    timestamptz,
  last_error      text check (length(last_error) <= 2000),
  state           jsonb,                  -- cash, BTC, stop, equity, peak, halted after last_end
  summary         jsonb,
  foreign key (profile_id, revision) references trading.bot_profile_drafts (profile_id, revision) on delete restrict,
  check ((status = 'running') = (stopped_at is null)),
  check (status = 'running' or stop_reason is not null)
);
create index on trading.paper_runs (created_at desc);
create index on trading.paper_runs (source_run_id);

-- Identity, spec, start and cash never change; running → stopped | diverged only; never deleted.
create function trading.paper_runs_guard() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'paper books are kept; delete is not allowed';
  end if;
  if (new.paper_id, new.request_id, new.created_by, new.created_at, new.source_run_id, new.profile_id, new.revision,
      new.profile_hash, new.spec, new.spec_hash, new.engine_version, new.start_at, new.initial_cash)
     is distinct from
     (old.paper_id, old.request_id, old.created_by, old.created_at, old.source_run_id, old.profile_id, old.revision,
      old.profile_hash, old.spec, old.spec_hash, old.engine_version, old.start_at, old.initial_cash) then
    raise exception 'paper book % spec is frozen', old.paper_id;
  end if;
  if old.status <> 'running' and (new.status, new.stopped_at, new.stop_reason, new.last_end, new.state)
                                 is distinct from (old.status, old.stopped_at, old.stop_reason, old.last_end, old.state) then
    raise exception 'paper book % is % and cannot change', old.paper_id, old.status;
  end if;
  if new.last_end < old.last_end then
    raise exception 'paper book % cannot step backwards', old.paper_id;
  end if;
  return new;
end $$;
create trigger paper_runs_guard before update or delete on trading.paper_runs
  for each row execute function trading.paper_runs_guard();

-- BTCUSDT spot 1h bars as the runner first saw them. Shared by all books; never updated.
create table trading.paper_bars (
  open_time  timestamptz primary key check (open_time = date_trunc('hour', open_time)),
  open       double precision not null check (open > 0),
  high       double precision not null,
  low        double precision not null check (low > 0),
  close      double precision not null check (close > 0),
  volume     double precision not null check (volume >= 0),
  seen_at    timestamptz not null default now(),
  check (high >= greatest(open, close, low) and low <= least(open, close)),
  check (seen_at >= open_time + interval '1 hour')
);

create table trading.paper_events (
  paper_id     uuid not null references trading.paper_runs (paper_id) on delete restrict,
  key          text not null check (key ~ '^(decision|buy|sell|skip|halt):\d{4}-\d\d-\d\dT\d\d:00:00Z$'),
  kind         text not null check (kind in ('decision', 'buy', 'sell', 'skip', 'halt') and key like kind || ':%'),
  at           timestamptz not null,
  payload      jsonb not null,
  recorded_at  timestamptz not null default now(),
  primary key (paper_id, key)
);
create index on trading.paper_events (paper_id, at desc);

create table trading.paper_daily (
  paper_id     uuid not null references trading.paper_runs (paper_id) on delete restrict,
  day          date not null,
  cash         double precision not null,
  qty          double precision not null check (qty >= 0),
  close        double precision,
  equity       double precision not null,
  bh           double precision not null,
  recorded_at  timestamptz not null default now(),
  primary key (paper_id, day)
);

-- Paper vs a replay on Binance's archive, one small report per book per finished day.
create table trading.paper_compare_days (
  paper_id     uuid not null references trading.paper_runs (paper_id) on delete restrict,
  day          date not null,
  report       jsonb not null,
  recorded_at  timestamptz not null default now(),
  primary key (paper_id, day)
);

create function trading.paper_append_only() returns trigger
language plpgsql set search_path = '' as $$
begin
  raise exception '% is append-only', tg_table_name;
end $$;
create trigger paper_bars_append_only before update or delete on trading.paper_bars
  for each row execute function trading.paper_append_only();
create trigger paper_events_append_only before update or delete on trading.paper_events
  for each row execute function trading.paper_append_only();
create trigger paper_daily_append_only before update or delete on trading.paper_daily
  for each row execute function trading.paper_append_only();
create trigger paper_compare_days_append_only before update or delete on trading.paper_compare_days
  for each row execute function trading.paper_append_only();

grant select, insert, update on trading.paper_runs to service_role;
grant select, insert on trading.paper_bars, trading.paper_events, trading.paper_daily, trading.paper_compare_days to service_role;
alter table trading.paper_runs enable row level security;
alter table trading.paper_bars enable row level security;
alter table trading.paper_events enable row level security;
alter table trading.paper_daily enable row level security;
alter table trading.paper_compare_days enable row level security;
