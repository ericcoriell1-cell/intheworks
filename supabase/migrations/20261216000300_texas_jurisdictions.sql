-- Texas counties for the statewide Texas layer (TDLR TABS, Comptroller sales tax permits,
-- TABC applications). Eric approved Texas + Phoenix Zoned-only corridors on 2026-12-15:
-- North Collin County, Katy-Fulshear, Fort Worth north, Georgetown-Leander.
-- Data is collected now; ops.coverage rows are added when each corridor's Zoned launch is set.

insert into ops.jurisdictions (jurisdiction_id, name, state, kind, county_geoid) values
  ('tx-collin-county', 'Collin County', 'TX', 'county', '48085'),
  ('tx-denton-county', 'Denton County', 'TX', 'county', '48121'),
  ('tx-tarrant-county', 'Tarrant County', 'TX', 'county', '48439'),
  ('tx-harris-county', 'Harris County', 'TX', 'county', '48201'),
  ('tx-fort-bend-county', 'Fort Bend County', 'TX', 'county', '48157'),
  ('tx-waller-county', 'Waller County', 'TX', 'county', '48473'),
  ('tx-williamson-county', 'Williamson County', 'TX', 'county', '48491')
on conflict (jurisdiction_id) do nothing;
