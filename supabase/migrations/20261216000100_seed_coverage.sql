-- Jurisdictions and product coverage (approved plan, 2026-12-15).
-- Census place codes are filled from registry.geographies after the load, not typed here.

insert into ops.jurisdictions (jurisdiction_id, name, state, kind, county_geoid) values
  ('ut-lehi',             'Lehi',               'UT', 'city',      '49049'),
  ('ut-saratoga-springs', 'Saratoga Springs',   'UT', 'city',      '49049'),
  ('ut-eagle-mountain',   'Eagle Mountain',     'UT', 'city',      '49049'),
  ('ut-american-fork',    'American Fork',      'UT', 'city',      '49049'),
  ('ut-vineyard',         'Vineyard',           'UT', 'city',      '49049'),
  ('ut-utah-county',      'Utah County',        'UT', 'county',    '49049'),
  ('in-jeffersonville',   'Jeffersonville',     'IN', 'city',      '18019'),
  ('in-sellersburg',      'Sellersburg',        'IN', 'town',      '18019'),
  ('in-charlestown',      'Charlestown',        'IN', 'city',      '18019'),
  ('in-river-ridge',      'River Ridge Development Authority', 'IN', 'authority', '18019'),
  ('in-clark-county',     'Clark County',       'IN', 'county',    '18019');

-- Newsletter stays three towns per corridor; Zoned and the map go wider (Eric, 2026-12-15).
insert into ops.coverage (jurisdiction_id, product, corridor, since, note)
select j, p, 'lehi', date '2026-12-10', null
from unnest(array['ut-lehi', 'ut-saratoga-springs', 'ut-eagle-mountain']) j,
     unnest(array['newsletter', 'zoned', 'map']) p
union all
select j, p, 'lehi', date '2026-12-16', 'Zoned + map only; not in the free newsletter for now'
from unnest(array['ut-american-fork', 'ut-vineyard', 'ut-utah-county']) j,
     unnest(array['zoned', 'map']) p
union all
select j, p, 'jeffersonville', date '2026-12-14', null
from unnest(array['in-jeffersonville', 'in-sellersburg', 'in-charlestown']) j,
     unnest(array['newsletter', 'zoned', 'map']) p
union all
select j, p, 'jeffersonville', date '2026-12-14', null
from unnest(array['in-river-ridge', 'in-clark-county']) j,
     unnest(array['zoned', 'map']) p;

-- The source catalog lives in pipeline/config/sources.json and is written to ops.sources by
-- `python -m collectors sync-sources`, so code and catalog change together in one pull request.
