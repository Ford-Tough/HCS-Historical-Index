# HCS Historical Project Index and Buyout Assistant

Handoff brief for Claude Code. Written 2026-11-29 from a planning session in the "Hillwood Solo Leveling" Claude Project. Read this whole file before doing any work in this repo.

## 1. What we are building

**Phase A: Historical Project Index.** A structured index of every completed Hillwood Construction Services (HCS) job in Box, enriched with Procore data where it exists. Each job gets as much detail as can be reliably extracted: size, type, scope, cost, trades and subs, change orders and their causes, and lessons learned. Every value links back to its source file or record.

**Phase B: Buyout Assistant.** A tool for HCS PMs that sits on top of the index and:

- finds past jobs similar in size, type and scope to a job being bought out, pursued or researched
- produces a scope checklist by trade so nothing gets missed during buyout
- drafts SOWs and subcontract Exhibit A scope language from past jobs
- flags lessons learned and recurring change orders by trade and project type

Phase A comes first. Do not build Phase B until the index has been reviewed by Ford and tested by at least one PM.

## 2. Owner and working style

- **Owner:** Ford Nwosu, Manager of Construction Technology, HCS (Dallas). Ford builds hands-on and reviews output himself.
- **Be direct and technically honest.** Give the "why" behind recommendations. If something is wrong or a plan won't work, say so plainly.
- **Edits are surgical.** Change only what was asked, with no collateral edits to untouched content. Ford reviews page by page and makes targeted edits himself.
- **No em dashes or en dashes anywhere,** in code comments, generated text, docs or spreadsheet content. Verify with grep after generating any text output.
- **Writing style:** plain professional prose, no AI-sounding phrasing, no abstract noun chains, no choppy short sentences. Bullets should be outcome-forward and lead with specifics.
- **HCS house style for documents:** navy `#16264a`, gold `#c9a24b`, Helvetica, gold rule under the main title, square gold bullets, footer with document title left and page number right, 18pt title. PDFs go through ReportLab.
- **Every recommendation must pass a four-question test:** Is it a real problem? Will it get real adoption? Is there measurable value? Is there a simpler alternative?

## 3. Organization context (non-negotiable rules)

- **Keep the entities separate.** HCS, AllianceTexas, HIP (Hillwood Investment Properties, which oversees most non-Texas regions) and HP (Hillwood Properties, which oversees AllianceTexas and most of Texas) are distinct entities under the Hillwood umbrella. Never conflate them in data or documents. The client entity is its own index field.
- **Hillwood's parent is The Perot Companies.** Its enterprise AI Policy (effective 2026-03-10) applies, and only sanctioned AI tools may be used.
- **People relevant to this project:**
  - **Brian Pierce, VP.** Owns all PreCon technology decisions and is Ford's direct leader. Buyout overlaps PreCon, so Brian needs to see the pilot.
  - **John Shaw, VP/Director of Operations.** Regional PMs report to him. PMs are the end users of the Buyout Assistant.
  - **Greg Edwards.** Owns Procore, Box (reluctant Box admin), contracts and subcontract template changes. He is the approval gate for subcontract template modifications.
  - **Cesar (IT developer, Box admin).** Needs leadership approval before granting Ford elevated Box access.
  - **Brandi Williams (Controller) and Kurt Doerries (Senior Accountant).** Their teams own JDE. Ask them if we need JDE final job cost data.
  - **Regional PMs:** Rusty Bratton (DFW), Payton Witt (Atlanta, Cincinnati, Memphis, East Central, Southeast), Jim Whitehead (Northeast), Scott Kittrell (Houston, San Antonio, Austin). Operations managers: Abraham Beyene, Marco Venegas.
- **HCS tech stack:** Procore (since 2017), JD Edwards E1 integrated through Calance, Box, Microsoft Office, MS Project, Bluebeam. **Ediphi** replaces BuildingConnected and ProEst starting December 2026. Ediphi may hold its own historical cost data, so confirm with Brian what Ediphi will cover before building any cost-per-SF comparison features. The scope-gap, lessons-learned and recurring-change-order features are useful either way.
- **Change order flow in Procore:** Change Event, then PCO, then CCO (owner side). SCOs (subcontractor change orders) are also generated from PCOs.

## 4. Decisions made so far

| Decision | Status |
|---|---|
| Regions in scope | All regions: 401000 TX, 403000 EC/MS, 404000 NE, 405000 SE, 562000 CA |
| Box access method | Box MCP connector, read-only under Ford's own login. Box API credentials (developer app) are not expected anytime soon, so we slow-roll through the connector. |
| Procore access | Ford's service account app (Client Credentials) has company-level read access to all projects |
| Definition of "completed" | **TBD.** Index everything first and circle back. Store the signals (which root/bucket the folder sits in, Procore status, whether the closeout folder has files) so the rule can be applied later. |
| Pilot set | No preference from Ford. Build a broad baseline across many jobs, ideally all of them at Tier 3 depth. |
| Index storage | Local or Ford's OneDrive first. A permanent restricted Box location will be chosen later. |
| Build environment | Claude Code on Ford's laptop. The cloud chat workspace could not reach api.procore.com (blocked by its network allowlist). |

## 5. Box structure (verified 2026-11-29)

All project data lives under **HCS OPS & PRECON** (`128268190478`).

### Project roots

| Root | Folder ID | Size | Notes |
|---|---|---|---|
| PROJECTS | `128313864134` | ~4.8 TB | Active jobs plus nested per-region archive buckets for 2021 to 2024 |
| PROJECTS-ARCHIVED | `121673700037` | ~1.8 TB | Older completed jobs. Last modified 2025-06 |

### Region and bucket containers (list these to build the census)

| Root | Container | Folder ID | Items found |
|---|---|---|---|
| ARCHIVED | 401000 - TX | `10999758133` | 309 (about 292 job folders plus misc) |
| ARCHIVED | 403000 - MS | `121733266558` | 3 |
| ARCHIVED | 404000 - NE | `121733725413` | 2 |
| ARCHIVED | 405000 - SE | `121733761352` | 0 |
| ARCHIVED | 562000 - CA | `11009094695` | 99 |
| PROJECTS | 401000 - TX (top level) | `128314391457` | 52 (44 job folders) |
| PROJECTS | TX / 1) 2021-Archived Projects | `143264543789` | 20 |
| PROJECTS | TX / 2) 2022-23 Archived | `208410701280` | 21 |
| PROJECTS | TX / 3) 2024 Projects | `291764404114` | 45 |
| PROJECTS | 403000 - EC (top level) | `128314410254` | 19 (13 job folders) |
| PROJECTS | EC / 1) Archived Projects 2022-2024 | `291768230081` | 17 |
| PROJECTS | 404000 - NE (top level) | `128313542374` | 20 (15 job folders) |
| PROJECTS | NE / 1) Archived Projects 2023-2024 | `291768952194` | 20 |
| PROJECTS | 405000 - SE (top level) | `128313773239` | 14 (12 job folders) |
| PROJECTS | SE / 1) Archived Projects 2023-2024 | `291767176007` | 8 |
| PROJECTS | 562000 - CA (top level) | `128313697694` | 19 (about 16 job folders) |
| PROJECTS | CA / Archived | `291965624648` | 17 (15 job folders) |

Total is roughly 630 job folders. The census was taken in chat but not saved to a file. **Rebuild it programmatically** by listing the containers above, so we don't depend on hand-transcribed folder IDs. The jobs in the nested 2021 to 2024 buckets are the highest-value records, because they are fully in the Procore era and most likely follow the standard folder template.

### Census quirks to handle in parsing

- **Job number format.** Folder names start with a 6-digit job number. The prefix is the region code (401, 403, 404, 405, 562). Older CA jobs use 5608xx and 5609xx. The 409990 folders are misc or overhead buckets, not jobs.
- **Region code means home office, not location.** TX-numbered jobs include Jacksonville FL, Phoenix AZ, Raleigh, Milwaukee, Charleston, Detroit (DET6) and New Haven CT. Store the region code and the physical location as separate fields.
- **Duplicates across roots.** Examples: `401661 Amazon DAL3` is in both ARCHIVED TX and TX 2021; `401716 Commerce 635 Bldg 2` is in both TX 2022-23 and TX top level; `403010 Gallaway` is in both EC top level and the EC archive; `562092 GWS Building 8` is in both CA top level and the CA archive. Dedupe on job number and keep every folder ID as a source.
- **Misfiled jobs.** For example, `401681 Legacy Park Building 5` sits under ARCHIVED 403000 - MS. Region 403000 is labeled "EC" in PROJECTS and "MS" in ARCHIVED.
- **Bare-number twins in the CA archive.** Folders named only `562013`, `562017`, `562046`, `562047`, `562052`, `562053`, `562055`, `562057`, `562058`, `562059` and `562061` sit beside the fully named folders. These, plus folders named "Project Mates Archive", are likely Projectmates-era exports. Merge them into the matching job.
- **Noise in names.** Some folder names have a user email appended (for example "(rahman.momin@hillwood.com)"), which is a personal-copy artifact. Others are "DO NOT USE", "(1)" or template copies. Non-job folders include New Project Setup, Recordings, Sandbox, Unconditional Waivers, Community Service, regional call or meeting folders, Subcontractor License, NE Tools, SE Resources, Material Release Tracking, HCS Dallas, Archive Alliance TX, MBCI Projects 2004 and others.
- **Delivery role.** Some jobs are not GC jobs: "Owners Rep", "-CM", "PreCon" or "Pre Construction" only, "Program Mgmt", "ROM". Capture the delivery role so these don't pollute buyout comparisons.
- **Type keywords in names:** TI, Shell, Spec, BTS, Make Ready, Remodel, Renovation, Mass Grading, Sitework, Infrastructure, Offsite, Demo or Demolition, Parking, Hangar, Expansion, Repairs, Traffic Signal, HOP. Use these to seed project type, but confirm against documents where possible.
- **Park and building codes** (AG, AGW, WP, LTC, HC or HWC, DTC, ACN, ACE, ACC, CTC, TC, GSW or GWS, SCCII, NSBBP, WHBC, LP) identify the park. They are useful for similarity matching, since jobs in the same park often share owners, AHJs and site conditions.
- **Danger file.** The PROJECTS root contains `api-sandbox-monthly.procore.com.har`. HAR files can contain session tokens. Do not read or ingest it.

### Standard project folder template (newer jobs)

Defined in `PROJECTS/New Project Setup` (`11000060454`). A TX copy also exists (`143264571819`).

- **1. PRECONSTRUCTION:** Construction Estimates, Drawing & Design Files, Geotech Reports, Project Start up, SWPPP
- **2. CONSTRUCTION:** Current IFC Drawings, Owner, Photos, PROJECT INFO, Project Scans, Request for Information - RFIs, Subcontractors, Submittals
- **3. CLOSE OUT:** 01 Record Drawings, 02 O & M Documentation, 03 Testing & Commissioning Reports, 04 DONE DONE, 05 Subcontractors, 06 Warranty Documentation, 07 Post Project Documentation, plus the HIP and HP Project Closeout Checklists (.xls)

Older archived jobs will not follow this template. Discover their layout per job and record which template version the job uses.

### Other Box sources worth ingesting

| Source | ID | Why |
|---|---|---|
| LESSONS LEARNED folder | `11000241263` | Existing lessons-learned data |
| MASTER_LessonLearnedLog.xls | `92477612768` | Master log, last updated 2026-08. Old .xls format, so it needs xlrd |
| MASTER_LessonLearnedLog (Matthew.DiMarco).xls | `1755558637689` | Second copy. Diff it against the master |
| Lesson Learned Log Template .xls | `92472238358` | Shows the log schema |
| FORMS & TEMPLATES | `10999527568` | Subcontract and SOW templates for Phase B |
| PRECONSTRUCTION | `125752439973` | PreCon standards and estimating references |
| HCS PROCESSES & BEST PRACTICES | `11064184173` | Process context |

A root-level search also returned folders named "Reference Projects" (`429291112559`, `429295295194`), "Similar Projects" (`350960505251`) and "Completed PCOs" (`409975710951`). Their location and contents are unverified. Check them early, since someone may already have curated exactly what we need.

The HCS Process Manual (2023 edition) lives in Box (`Process Manual 2023`, `223450057995`) and in Ford's Google Drive. Section 19 warns against certain Procore buttons because of JDE integration risk. This is read-only work, but it's worth knowing.

## 6. Extraction approach

**Do not sweep every file.** Most of the ~6.6 TB is drawings, photos, scans, submittals and O&M manuals, which have little value for buyout. Use targeted extraction in tiers.

### Tier 3: every job (names only, cheap)

Parse folder names into job number, name, region code, park or building code, type keywords, delivery role, source folder IDs, root and bucket. Record a template version and a closeout signal (whether `3. CLOSE OUT` has files in it).

### Tier 1: Procore (every job since about 2017, structured data)

Pull for every company project:

- project list and details: number, name, status, dates, address, square footage if populated, stage, project type
- prime contract value and revised value
- commitments (subcontracts and purchase orders) with vendor, cost code, line items and values
- commitment change orders and SCOs
- change events and PCOs with reasons or descriptions, mapped to cost codes and trades
- the budget view, if useful for original vs. revised comparisons

Match Procore projects to Box folders by job number.

### Tier 2: selected Box documents (scope, lessons, pre-Procore jobs)

Target in this priority order:

1. Estimates and bid levelings
2. Executed subcontracts and Exhibit A scopes (inclusions and exclusions)
3. Change order logs
4. PROJECT INFO sheets
5. Post Project Documentation and closeout checklists
6. Any lessons-learned files

**Skip:** drawings (except perhaps a cover sheet for building SF), photos, scans, submittals, O&M manuals and SWPPP.

**Slow-roll through the Box MCP connector.** Process a batch of jobs per session. Keep a progress ledger (job, tier completed, timestamp, errors) so every run resumes where the last one stopped. Prefer reading file text directly over Box AI extract tools, since Box AI calls consume Box AI units. Use them only where text reading fails, such as scanned PDFs.

## 7. Procore API notes

- The app is "HCS Huddle Deck Pipeline", using Service Account Authentication (Client Credentials). Ford is opening read access company-wide. Write tools will be separate apps, so **this project is read-only.**
- Project-level permissions granted (read): Budgeting, Photos, Commitments, Change Events, Change Orders, RFIs & Submittals, Daily Log, Documents, Schedule.
- **Production:** token endpoint `https://login.procore.com/oauth/token`, data base URL `https://api.procore.com/rest/v1.0/`. Send the `Procore-Company-Id` header.
- **Sandbox** (verified earlier in Postman): token `https://login-sandbox.procore.com/oauth/token`, base `https://sandbox.procore.com/rest/v1.0/`, company `4289290`, project `364742`. Sandbox credentials fail against `login.procore.com` with "unknown client".
- **Path patterns are inconsistent across resources.** RFIs are path-based (`/projects/{project_id}/rfis`), while images are query-based (`/images?project_id=`). Verify each endpoint individually against Procore's docs before writing bulk code. Do not assume a pattern.
- **Handle pagination and rate limits.** Cache raw JSON responses to disk per project and endpoint, so re-parsing never needs a re-pull.
- **Credentials** come from environment variables or a local `.env` excluded by `.gitignore`. Never print, log or commit the client secret.

## 8. Index schema (v0, expect revision after the pilot)

Store the source of truth in SQLite (`index/hcs_project_index.sqlite`). Generate an Excel view (`HCS_Project_Index.xlsx`) with one tab per table plus a Sources tab and a README tab.

**projects**

`job_number (PK)`, `job_name`, `region_code`, `location_city_state`, `park_code`, `building`, `client_entity` (HIP / HP / AllianceTexas / third party / unknown), `owner_or_tenant`, `project_type` (shell, spec TI, tenant TI, BTS, make ready, remodel, sitework, mass grading, infrastructure, hangar, parking, demo, other), `delivery_role` (GC / CM / owners rep / precon only / program mgmt), `building_sf`, `site_acres`, `contract_value_original`, `contract_value_final`, `start_date`, `substantial_completion_date`, `duration_days`, `architect`, `civil_engineer`, `procore_project_id`, `procore_status`, `box_folder_ids` (all of them), `box_root_bucket`, `template_version`, `closeout_signal`, `completeness_score`, `tiers_done`, `notes`

**trade_buyouts**

`id`, `job_number`, `cost_code`, `trade`, `vendor`, `commitment_type` (subcontract / PO), `original_value`, `final_value`, `value_per_sf`, `scope_inclusions`, `scope_exclusions`, `source_ref`

**change_orders**

`id`, `job_number`, `level` (change event / PCO / CCO / SCO), `number`, `title`, `cost_code`, `trade`, `vendor`, `amount`, `cause_category` (owner change, design error or omission, unforeseen condition, missed scope or buyout gap, code or AHJ, schedule or acceleration, allowance reconciliation, other), `description`, `date`, `source_ref`

**lessons_learned**

`id`, `job_number`, `trade`, `phase` (precon, buyout, construction, closeout), `category`, `lesson`, `recommended_action`, `source_ref` (Box file ID or log row)

**sources**

`source_ref`, `system` (box / procore / jde), `id`, `path_or_endpoint`, `retrieved_at`

**Rules:**

- Every extracted value must have a `source_ref`. If a value can't be sourced, leave it null. Never guess or infer numbers.
- Tag cause categories conservatively and keep the original description text.
- Flag low-confidence classifications in a `confidence` column, not silently.
- Sub pricing is sensitive. The index must stay in restricted locations and never be shared with subcontractors.

## 9. Suggested repo layout

```
hcs-project-index/
  CLAUDE.md
  .env                # PROCORE_CLIENT_ID, PROCORE_CLIENT_SECRET, PROCORE_COMPANY_ID (gitignored)
  .gitignore
  config/containers.yaml      # Box container IDs from section 5
  src/
    box_census.py             # Tier 3 folder listing and name parsing
    procore_pull.py           # Tier 1 raw pulls to cache/
    box_extract.py            # Tier 2 targeted document extraction
    build_index.py            # merges everything into SQLite and builds the xlsx
  cache/procore/{project_id}/{endpoint}.json
  cache/box/{folder_id}/...
  index/hcs_project_index.sqlite
  index/HCS_Project_Index.xlsx
  ledger/progress.csv
```

Point `index/` output at Ford's OneDrive sync folder once he confirms the path.

## 10. Build sequence

1. **Census.** Re-list all containers in section 5, parse names, dedupe by job number, and write the projects table at Tier 3 depth. Report counts by region, bucket, type and delivery role, plus a list of unparseable folders for Ford to review.
2. **Procore pull.** Verify each endpoint on one known project first, such as `401814 ACN4 - Celestica TI` or `401810 WP24 Steel Dragon TI`. Then pull company-wide into the cache and match to job numbers.
3. **Lessons-learned logs.** Ingest the master log and the DiMarco copy, and map entries to job numbers.
4. **Check the curated folders.** Look at Reference Projects, Similar Projects and Completed PCOs.
5. **Tier 2 pilot.** Run 15 to 20 varied jobs across all regions, types, sizes and eras. Learn which documents reliably exist and adjust the schema.
6. **Ford review, then one PM test** on a live buyout.
7. **Scale Tier 2** across all jobs, in slow-roll batches.
8. **Phase B design,** only after the above.

## 11. Open questions

- What is the rule for "completed"? (Deferred.)
- What is the exact OneDrive folder path for the index output?
- Is the Box MCP server approved for Claude Code under the Hillwood Enterprise account?
- What usage cap should apply to Claude Code? Sweeps can be heavy.
- Will Ediphi's historical cost data overlap the index? (Ask Brian Pierce.)
- Is JDE final job cost needed, or is Procore enough? (Ask Brandi Williams or Kurt Doerries.)
- Where is the permanent restricted Box location, and who has access?

## 12. Do not

- Write to Box or Procore. This project is read-only.
- Read every file in a project folder.
- Conflate HCS, HIP, HP and AllianceTexas.
- Commit credentials, or ingest the .har file.
- Use em dashes or en dashes in any output.
- Make broad edits Ford didn't ask for.
