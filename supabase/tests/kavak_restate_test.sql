-- Kavak: precio de contado y corte de historia (migration 20270214120000_kavak_cash_price_restate.sql,
-- docs/KAVAK_PRECIO_CONTADO.md): change_kind 'restate' and the price history that starts at the last one, in
-- listing_price_tracks() and price_check_listing().
-- Run with: supabase test db
begin;
create extension if not exists pgtap with schema extensions;
select plan(10);

-- Listing ids 996101-996103, ARS, a source that is on (Kavak).
insert into public.listings (id, source, external_id, url, title, make, model, price, currency, price_usd, status)
overriding system value
values (996101, 'kavak', 'PGTAP-RESTATE-1', 'https://example.test/restate-1', 'Pgtap Restate 1', 'Pgtap', 'Restate',
        9900, 'ARS', 9.9, 'active'),
       (996102, 'kavak', 'PGTAP-RESTATE-2', 'https://example.test/restate-2', 'Pgtap Restate 2', 'Pgtap', 'Restate',
        10300, 'ARS', 10.3, 'active'),
       (996103, 'kavak', 'PGTAP-RESTATE-3', 'https://example.test/restate-3', 'Pgtap Restate 3', 'Pgtap', 'Restate',
        9800, 'ARS', 9.8, 'active');

create temporary table t_snap (listing_id bigint, days integer, price numeric, kind text);
insert into t_snap values
  -- 1: financed 10.000 → 9.800 (a drop), then the cash 10.100 (restate, +3 %), then a real drop to 9.900
  (996101, 10, 10000, 'new'), (996101, 8, 9800, 'price'), (996101, 5, 10100, 'restate'), (996101, 2, 9900, 'price'),
  -- 2: the restate is the last one: nothing to compare yet
  (996102, 10, 10000, 'new'), (996102, 3, 10300, 'restate'),
  -- 3: no restate: the whole history, as before
  (996103, 10, 10000, 'new'), (996103, 4, 9800, 'price');

insert into public.listing_snapshots (listing_id, observed_at, price, currency, price_usd, fx_rate, attrs_hash, change_kind)
select listing_id, date_trunc('day', now()) - make_interval(days => days) + interval '12 hours',
       price, 'ARS', price / 1000, 1000, 'h', kind
  from t_snap;

create temporary table t_track as
select * from public.listing_price_tracks(array[996101, 996102, 996103]::bigint[]);

-- ------------------------------------------------------------ the check
select lives_ok($$insert into public.listing_snapshots (listing_id, price, currency, attrs_hash, change_kind)
                  values (996103, 9800, 'ARS', 'h', 'restate')$$, 'change_kind admits restate');
select throws_ok($$insert into public.listing_snapshots (listing_id, price, currency, attrs_hash, change_kind)
                   values (996103, 9800, 'ARS', 'h', 'bogus')$$, '23514', null, '... and still refuses an unknown kind');
delete from public.listing_snapshots where listing_id = 996103 and change_kind = 'restate';

-- ------------------------------------------------------------ listing_price_tracks
select results_eq($$select drops, rises, first_price, last_price, cum_pct from t_track where listing_id = 996101$$,
                  $$values (1, 0, 10100::numeric, 9900::numeric, 2.0::numeric)$$,
                  'from the restate on: the real drop counts, the drop and the rise across the restate do not');
select is((select first_at from t_track where listing_id = 996101),
          date_trunc('day', now()) - interval '5 days' + interval '12 hours', '... first_at is the restate');
select is((select last_drop_at from t_track where listing_id = 996101),
          date_trunc('day', now()) - interval '2 days' + interval '12 hours', '... last_drop_at is the real drop');
select results_eq($$select drops, rises, first_price, last_price, cum_pct from t_track where listing_id = 996102$$,
                  $$values (0, 0, 10300::numeric, 10300::numeric, 0.0::numeric)$$,
                  'a restate as the last snapshot: no drop, no rise, nothing fell');
select results_eq($$select drops, rises, first_price, cum_pct from t_track where listing_id = 996103$$,
                  $$values (1, 0, 10000::numeric, 2.0::numeric)$$,
                  'without a restate the whole history counts, as before');

-- ------------------------------------------------------------ price_check_listing
select is((select jsonb_agg(s -> 'price' order by s ->> 'observed_at')
             from jsonb_array_elements(public.price_check_listing(996101, false) -> 'snapshots') s),
          '[10100, 9900]'::jsonb, 'price_check_listing: the restate and the prices after it');
select is(jsonb_array_length(public.price_check_listing(996102, false) -> 'snapshots'), 1,
          '... the restate alone when it is the last one');
select is(jsonb_array_length(public.price_check_listing(996103, false) -> 'snapshots'), 2,
          '... and every new/price snapshot without a restate');

select * from finish();
rollback;
