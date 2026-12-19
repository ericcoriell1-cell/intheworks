# Source coverage checklist

Generated from `pipeline/config/coverage_checklist.json` (checked 2026-12-19). Do not edit by hand.

Legend: ✅ live · 🟠 scheduled_not_built · 🟡 file · 📨 requested · ✋ manual · ⛔ blocked · 🕸 stale_source · ∅ none_found · ∅ checked_nothing · ❓ unchecked · – n/a

| Town | agendas | project_list | permits | gis | events | library | schools | roads_transit | business | property |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ut-lehi` | ✅ | ∅ | 📨 | ∅ | ⛔ | ❓ | ❓ | ❓ | ❓ | ❓ |
| `ut-saratoga-springs` | ✅ | 🟠 | 📨 | ❓ | 🟡 | ❓ | ❓ | ❓ | ❓ | ❓ |
| `ut-eagle-mountain` | ✅ | ∅ | 📨 | ∅ | 🟡 | ❓ | ❓ | ❓ | ❓ | ❓ |
| `ut-american-fork` | ✅ | 🟡 | 📨 | ❓ | 🟡 | 🟡 | ❓ | ❓ | ❓ | ❓ |
| `ut-vineyard` | ✅ | ∅ | 📨 | ❓ | 🕸 | ❓ | ❓ | ❓ | ❓ | ❓ |
| `ut-utah-county` | ✅ | ❓ | ❓ | ❓ | ❓ | – | – | ❓ | ❓ | ❓ |
| `ut-state` | – | – | ✋ | ❓ | – | – | – | ❓ | ✋ | ❓ |
| `in-jeffersonville` | 🟡 | ❓ | 📨 | ❓ | 🟡 | 🟡 | ❓ | ❓ | ∅ | 🟡 |
| `in-sellersburg` | 🟡 | ❓ | 📨 | ❓ | ✋ | ❓ | ❓ | ❓ | ∅ | 🟡 |
| `in-charlestown` | 🟡 | ❓ | 📨 | ❓ | 🟡 | ❓ | ❓ | ❓ | ∅ | 🟡 |
| `in-river-ridge` | 🟡 | ❓ | ❓ | ❓ | – | – | – | ❓ | ❓ | 🟡 |
| `in-clark-county` | ❓ | ❓ | ❓ | ❓ | 🟡 | 🟡 | ❓ | ❓ | ❓ | 🟡 |

## Gaps (85 cells need work or a decision)

- **ut-lehi / events**: blocked. events.lehi-ut.gov returns 403. Needs a feed or permission from Lehi. Thanksgiving Point covers part.
- **ut-lehi / library**: unchecked. Lehi City Library calendar
- **ut-lehi / schools**: unchecked
- **ut-lehi / roads_transit**: unchecked. Lehi city road projects, UDOT
- **ut-lehi / business**: unchecked. Lehi business license list (GRAMA?)
- **ut-lehi / property**: unchecked. Utah County recorder
- **ut-saratoga-springs / project_list**: scheduled_not_built. RAP sheet PDF (DocumentCenter/View/9855) was loaded by hand; no collector code runs it.
- **ut-saratoga-springs / gis**: unchecked
- **ut-saratoga-springs / events**: file. Weekly via old events_scraper + import_events by hand; catalog says feed but no collector code.
- **ut-saratoga-springs / library**: unchecked
- **ut-saratoga-springs / schools**: unchecked
- **ut-saratoga-springs / roads_transit**: unchecked
- **ut-saratoga-springs / business**: unchecked
- **ut-saratoga-springs / property**: unchecked
- **ut-eagle-mountain / events**: file. Old events_scraper by hand; no collector code.
- **ut-eagle-mountain / library**: unchecked
- **ut-eagle-mountain / schools**: unchecked
- **ut-eagle-mountain / roads_transit**: unchecked
- **ut-eagle-mountain / business**: unchecked
- **ut-eagle-mountain / property**: unchecked
- **ut-american-fork / project_list**: file. Active and Pending Projects PDF (DocumentCenter/View/18060) loaded once via PR 23; file dated Jul 2026, newest entry Jun 30. Not in the catalog, no collector. Monthly report claimed; check city for updates.
- **ut-american-fork / gis**: unchecked
- **ut-american-fork / events**: file. Library, aquatics, closures via old events_scraper; the catalog's other category ids are empty.
- **ut-american-fork / library**: file. Category 29 programs and 14 closures, by hand.
- **ut-american-fork / schools**: unchecked
- **ut-american-fork / roads_transit**: unchecked
- **ut-american-fork / business**: unchecked
- **ut-american-fork / property**: unchecked
- **ut-vineyard / gis**: unchecked
- **ut-vineyard / events**: stale_source. Revize JSON has nothing after Nov 30 2026: city calendar not maintained.
- **ut-vineyard / library**: unchecked
- **ut-vineyard / schools**: unchecked
- **ut-vineyard / roads_transit**: unchecked
- **ut-vineyard / business**: unchecked
- **ut-vineyard / property**: unchecked
- **ut-utah-county / project_list**: unchecked
- **ut-utah-county / permits**: unchecked. Unincorporated county permits
- **ut-utah-county / gis**: unchecked. UGRC parcels used for outlines only
- **ut-utah-county / events**: unchecked
- **ut-utah-county / roads_transit**: unchecked
- **ut-utah-county / business**: unchecked
- **ut-utah-county / property**: unchecked. County recorder has a free recordings-by-date index; terms not yet checked.
- **ut-state / roads_transit**: unchecked. UDOT projects/construction feed, UTA, Mountain Land (MAG) plans
- **ut-state / gis**: unchecked. UGRC SGID layers (zoning, parcels, address points) are free and could replace several city GIS gaps
- **ut-state / property**: unchecked. SCR / EPA stormwater NOI (CGP) filings for new construction starts
- **in-jeffersonville / agendas**: file. WordPress media API scraper v0.1 exists in project files; catalog schedules in-docs weekly but no collector in pipeline/.
- **in-jeffersonville / project_list**: unchecked
- **in-jeffersonville / gis**: unchecked
- **in-jeffersonville / events**: file. Jeffersonville iCal + gosoin.com via project-files script; no pipeline collector.
- **in-jeffersonville / library**: file. jeffersonville.librarycalendar.com iCal
- **in-jeffersonville / schools**: unchecked. Greater Clark County Schools
- **in-jeffersonville / roads_transit**: unchecked. INDOT, Ohio River Bridges, city projects
- **in-jeffersonville / property**: file. STATS Indiana SDF via project-files script
- **in-sellersburg / agendas**: file. WordPress uploads, inconsistent names
- **in-sellersburg / project_list**: unchecked
- **in-sellersburg / gis**: unchecked
- **in-sellersburg / library**: unchecked
- **in-sellersburg / schools**: unchecked
- **in-sellersburg / roads_transit**: unchecked
- **in-sellersburg / property**: file
- **in-charlestown / agendas**: file. CivicPlus AgendaCenter
- **in-charlestown / project_list**: unchecked
- **in-charlestown / gis**: unchecked
- **in-charlestown / events**: file
- **in-charlestown / library**: unchecked
- **in-charlestown / schools**: unchecked
- **in-charlestown / roads_transit**: unchecked
- **in-charlestown / property**: file
- **in-river-ridge / agendas**: file. River Ridge Development Authority board packets: best B2B source (land sales).
- **in-river-ridge / project_list**: unchecked
- **in-river-ridge / permits**: unchecked
- **in-river-ridge / gis**: unchecked
- **in-river-ridge / roads_transit**: unchecked
- **in-river-ridge / business**: unchecked. Tenant list on riverridgecc.com
- **in-river-ridge / property**: file
- **in-clark-county / agendas**: unchecked. Commissioners, Plan Commission
- **in-clark-county / project_list**: unchecked
- **in-clark-county / permits**: unchecked
- **in-clark-county / gis**: unchecked
- **in-clark-county / events**: file. Clark County library iCal (libcal)
- **in-clark-county / library**: file
- **in-clark-county / schools**: unchecked
- **in-clark-county / roads_transit**: unchecked
- **in-clark-county / business**: unchecked
- **in-clark-county / property**: file. Sales disclosure file, weekly Fri; collector not in pipeline/
