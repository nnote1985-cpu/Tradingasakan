-- Backtest runs of saved draft revisions (docs/backtest-runs-plan.md). One row per run: the frozen spec
-- (whole draft body, period, costs, engine version) and its sha256, a queue status with a lease for the
-- research worker, and the finished result gzip-compressed. The spec never changes after insert; a
-- finished run (succeeded or failed) never changes at all; a result appears only together with
-- status 'succeeded'. Separate from every trading table: no worker or executor reads it.
-- Private like the rest of `trading`: RLS on, service_role only.
create table trading.backtest_runs (
  run_id          uuid primary key,
  request_id      uuid not null unique,
  created_by      uuid not null,
  created_at      timestamptz not null default now(),
  profile_id      uuid not null,
  revision        integer not null,
  profile_hash    text not null check (profile_hash ~ '^[0-9a-f]{64}$'),
  spec            jsonb not null check (spec ->> 'profile_hash' = profile_hash and (spec ->> 'revision')::int = revision),
  spec_hash       text not null check (spec_hash ~ '^[0-9a-f]{64}$'),
  engine_version  text not null,
  status          text not null default 'queued' check (status in ('queued', 'running', 'succeeded', 'failed')),
  attempts        integer not null default 0 check (attempts between 0 and 3),
  lease_owner     text,
  lease_until     timestamptz,
  started_at      timestamptz,
  finished_at     timestamptz,
  git_commit      text check (git_commit ~ '^[0-9a-f]{7,40}$'),
  dataset_hash    text check (dataset_hash ~ '^[0-9a-f]{64}$'),
  result_checksum text check (result_checksum ~ '^[0-9a-f]{64}$'),
  summary         jsonb,
  result_gz       bytea check (octet_length(result_gz) <= 2000000),
  error           text check (length(error) <= 2000),
  foreign key (profile_id, revision) references trading.bot_profile_drafts (profile_id, revision) on delete restrict,
  check ((status = 'succeeded') = (result_gz is not null and summary is not null and result_checksum is not null
                                   and dataset_hash is not null and finished_at is not null)),
  check ((status = 'failed') = (error is not null)),
  check (status <> 'running' or (lease_owner is not null and lease_until is not null))
);
create index on trading.backtest_runs (profile_id, created_at desc);
create index backtest_runs_open on trading.backtest_runs (created_at) where status in ('queued', 'running');

-- Allowed changes: queued → running (claim), running → running (re-claim after an expired lease),
-- running → succeeded | failed, queued | running → failed (gave up). Identity and spec never change.
create function trading.backtest_runs_guard() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'backtest runs are kept; delete is not allowed';
  end if;
  if old.status in ('succeeded', 'failed') then
    raise exception 'backtest run % is finished (%)', old.run_id, old.status;
  end if;
  if (new.run_id, new.request_id, new.created_by, new.created_at, new.profile_id, new.revision, new.profile_hash,
      new.spec, new.spec_hash, new.engine_version)
     is distinct from
     (old.run_id, old.request_id, old.created_by, old.created_at, old.profile_id, old.revision, old.profile_hash,
      old.spec, old.spec_hash, old.engine_version) then
    raise exception 'backtest run % spec is frozen', old.run_id;
  end if;
  if not ((old.status = 'queued' and new.status in ('running', 'failed'))
          or (old.status = 'running' and new.status in ('running', 'succeeded', 'failed'))) then
    raise exception 'backtest run % cannot go from % to %', old.run_id, old.status, new.status;
  end if;
  return new;
end $$;

create trigger backtest_runs_guard before update or delete on trading.backtest_runs
  for each row execute function trading.backtest_runs_guard();

grant select, insert, update on trading.backtest_runs to service_role;
alter table trading.backtest_runs enable row level security;
