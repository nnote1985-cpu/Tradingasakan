-- Price alerts (docs/price-alerts-plan.md): a target price set on the web, watched on the VM by the
-- tradingasakan-alerts service, sent to Telegram once. Display and notification only: nothing here
-- places or changes an order. Private like the rest of `trading`: RLS on, service_role only.
create table trading.price_alerts (
  id            bigint generated always as identity primary key,
  symbol        text not null check (symbol in ('BTCUSDT', 'ETHUSDT')),
  direction     text not null check (direction in ('above', 'below')),   -- above: price >= target; below: price <= target
  target        numeric(38, 18) not null check (target > 0),
  note          text not null default '' check (length(note) <= 200),
  created_by    text not null check (length(btrim(created_by)) > 0),
  created_at    timestamptz not null default now(),
  status        text not null default 'active' check (status in ('active', 'triggered', 'cancelled')),
  triggered_at  timestamptz,
  trigger_price numeric(38, 18) check (trigger_price > 0),
  notified_at   timestamptz,                                               -- Telegram accepted the message
  notify_error  text,
  cancelled_at  timestamptz,
  check ((status = 'triggered') = (triggered_at is not null and trigger_price is not null)),
  check ((status = 'cancelled') = (cancelled_at is not null)),
  check (notified_at is null or status = 'triggered')
);
create index price_alerts_active on trading.price_alerts (id) where status = 'active';
create index price_alerts_unsent on trading.price_alerts (id) where status = 'triggered' and notified_at is null;
create index on trading.price_alerts (created_at desc);

-- The alert itself never changes; status moves active -> triggered or active -> cancelled, once.
-- After that only the Telegram delivery fields (notified_at, notify_error) may be filled in.
create function trading.price_alerts_forward_only() returns trigger
language plpgsql set search_path = '' as $$
begin
  if tg_op = 'DELETE'
     or (new.id, new.symbol, new.direction, new.target, new.note, new.created_by, new.created_at)
        is distinct from (old.id, old.symbol, old.direction, old.target, old.note, old.created_by, old.created_at)
     or (old.status <> 'active' and (new.status, new.triggered_at, new.trigger_price, new.cancelled_at)
         is distinct from (old.status, old.triggered_at, old.trigger_price, old.cancelled_at))
     or (old.notified_at is not null and new.notified_at is distinct from old.notified_at) then
    raise exception '% on trading.price_alerts may only move an alert forward', tg_op;
  end if;
  return new;
end $$;
create trigger price_alerts_forward_only before update or delete on trading.price_alerts
  for each row execute function trading.price_alerts_forward_only();

-- One row: the watcher's heartbeat (about once a minute), so the page can say whether alerts are being watched.
create table trading.price_alert_watcher (
  id          smallint primary key default 1 check (id = 1),
  host        text not null,
  started_at  timestamptz not null,
  seen_at     timestamptz not null,
  prices      jsonb not null default '{}'::jsonb check (jsonb_typeof(prices) = 'object'),
  price_at    timestamptz,
  last_error  text
);

grant select, insert, update on trading.price_alerts, trading.price_alert_watcher to service_role;
grant usage on all sequences in schema trading to service_role;
alter table trading.price_alerts enable row level security;
alter table trading.price_alert_watcher enable row level security;
