-- Catalog gaps from /admin/catalog-misses, reviewed by Juan on 2026-12-05:
-- of production's 18 catalog_misses rows, these were real models or
-- spellings the assisted mode couldn't resolve. Fiat Tipo was asked twice.
-- Skipped: Mercedes 190E (before the catalog's 2003 cut), Toyota Fielder
-- (never sold in Argentina), motorcycles, «fiat 1», «glh», «150 xtec»
-- (unreadable), Honda Prelude (see below) and «BYD Yuan» alone (see below).
--
-- Researched 2026-12-05 for the Argentine market:
-- - Fiat Tipo: sedan only (the hatch and the wagon never came), launched in
--   December 2017 as 2018 models, 1.6 E-TorQ nafta with a 6-speed automatic,
--   Pop and Easy; sold until 2020 (Autocosmos 01/12/2017, 16valvulas launch
--   note, Monkey Motor, Autotest «Fiat Tipo Easy»; Opinautos lists 2017–2019).
-- - Toyota 4Runner: never sold by Toyota Argentina; the units here are
--   imports, 1990s up to 2004, nafta (V6/V8) and diesel, manual and
--   automatic (Mercado Libre listings). Like the Peugeot classics
--   (20261116120000) its years stay null, so no "se fabricó" warning.
-- - Chevrolet LUV: the Isuzu-based pickup GM sold here in the 1990s
--   (Opinautos: 1994–2000, 2.5 diesel; owners also report 2.2 nafta and a few
--   2001–2005 units imported from Ecuador/Chile). No 2003+ generation was
--   confirmed here (the LUV D-Max was Chile/Ecuador), so, like the classics,
--   year_from / year_to stay null instead of a range we can't back.
-- - Haval H7: launched by GWM (Grupo Antelo) in September 2026, 2.0 turbo
--   nafta 4WD and HEV 2WD, automatic (Autocosmos 24/09/2026, Autoweb,
--   16valvulas, iProfesional). The versions are named by drivetrain, not by
--   trim, so the version stays free text.
-- - Tesla Model 3: Tesla sells it online in Argentina since November 2026
--   (RWD and Premium Long Range; first deliveries March–April 2027: Autocosmos
--   20/11/2026, Parabrisas). A few imported used ones were already listed, so
--   year_from is the model's first year (2017), not the local launch.
-- - Honda Prelude: skipped. The only 2003+ generation is the 2026 hybrid,
--   sold in Brazil and Mexico but not announced for Argentina (16valvulas,
--   Autotest); the earlier ones ended in 2001.
--
-- Aliases (appended to the model row, never duplicated):
-- - Peugeot 308 «308hdi», Ford Maverick «maverik», Ford Focus «ficus»: as
--   people typed them.
-- - Audi «allroad»: both the A4 (B8/B9, 2009+) and the A6 (C5/C6) had an
--   Allroad, but the matcher has no year tie-break and the longest name
--   wins, so «allroad» goes on the A4 (the one listed today, and its trim
--   row «Allroad» already exists) and the A6 gets «a6 allroad», which is
--   longer and keeps «Audi A6 Allroad» on the A6. The A6 also gets the
--   Allroad trim.
-- - «BYD Yuan» alone: no alias. The same alias on Yuan Plus and Yuan Pro is
--   a tie that match_model leaves unresolved but resolve_vehicle's fuzzy
--   step silently settles on whichever model comes first; on one of them
--   it would also send every «BYD Yuan» listing title to that model. Left
--   for the user to pick from the list.
--
-- Same rows as seed.sql (which runs after migrations on `supabase db reset`).

with models (make, model, aliases, year_from, year_to, transmissions, fuels) as (values
  ('Fiat', 'Tipo', '{fiat tipo}', 2017, 2020, '{automatic}', '{nafta}'),
  ('Toyota', '4Runner', '{4 runner,4-runner}', null, null, '{manual,automatic}', '{nafta,diesel}'),
  ('Chevrolet', 'LUV', '{chevrolet luv}', null, null, '{manual}', '{diesel,nafta}'),
  ('Haval', 'H7', '{haval h7}', 2026, null, '{automatic}', '{nafta,hibrido}'),
  ('Tesla', 'Model 3', '{model3}', 2017, null, '{automatic}', '{electrico}')
)
insert into public.vehicle_catalog (make, model, trim, aliases, year_from, year_to, transmissions, fuels)
select make, model, null, aliases::text[], year_from::int, year_to::int, transmissions::text[], fuels::text[]
  from models
on conflict on constraint vehicle_catalog_unique do nothing;

-- Body types (docs/CARROCERIA.md), every row of the model.
update public.vehicle_catalog c set body_types = v.body_types::text[]
  from (values
    ('Fiat', 'Tipo', '{sedan}'),
    ('Toyota', '4Runner', '{suv}'),
    ('Chevrolet', 'LUV', '{pickup}'),
    ('Haval', 'H7', '{suv}'),
    ('Tesla', 'Model 3', '{sedan}')
  ) as v (make, model, body_types)
 where lower(c.make) = lower(v.make) and lower(c.model) = lower(v.model);

-- Trims, with the model row's body_types (as 20261103120000_catalog_all_trims).
insert into public.vehicle_catalog (make, model, trim, body_types)
select m.make, m.model, v.trim, m.body_types
  from (values
    ('Fiat', 'Tipo', 'Pop'),
    ('Fiat', 'Tipo', 'Easy'),
    ('Tesla', 'Model 3', 'RWD'),
    ('Tesla', 'Model 3', 'Long Range'),
    ('Audi', 'A6', 'Allroad')
  ) as v (make, model, trim)
  join public.vehicle_catalog m on m.make = v.make and m.model = v.model and m.trim is null
on conflict on constraint vehicle_catalog_unique do nothing;

-- Aliases of existing models, appended once.
update public.vehicle_catalog c
   set aliases = c.aliases || array(select a from unnest(v.aliases::text[]) a where a <> all (c.aliases))
  from (values
    ('Peugeot', '308', '{308hdi}'),
    ('Ford', 'Maverick', '{maverik}'),
    ('Ford', 'Focus', '{ficus}'),
    ('Audi', 'A4', '{allroad}'),
    ('Audi', 'A6', '{a6 allroad}')
  ) as v (make, model, aliases)
 where c.make = v.make and c.model = v.model and c.trim is null;
