# What is implemented

As of 25 December 2026, against the ContractMesh MVSP 0.1 specification. "Done" means that a test shows it. Section 5 of
the specification, control assurance, is in [AssuranceMesh](https://github.com/mfalck/assurancemesh).

## The acceptance criteria

| # | Criterion | Shown by |
|---|---|---|
| 1 | Project and contract | `test_1_projects_and_contracts_are_kept_apart` |
| 2, 3 | Requirement with its source; hierarchy | `test_2_and_3_a_requirement_keeps_its_source_and_can_have_children` |
| 4 | Interpretation and applicability | `test_4_interpretation_and_applicability_are_apart_from_the_text` |
| 5 | Mapping to a control | `test_5_to_8_mapping_and_compliance_are_separate_and_need_grounds` |
| | Mapping to a control objective, with its target and conclusion shown | `test_a_requirement_is_mapped_to_an_objective_and_shows_its_target`, `test_an_objective_that_changed_flags_the_conclusion_but_does_not_change_it` |
| 6 | A specific implementation | AssuranceMesh `test_each_implementation_has_its_own_status`; `test_a_mapping_to_one_implementation_follows_that_one` |
| 7 | Design, implementation and operation apart | AssuranceMesh `test_the_three_dimensions_are_concluded_apart_and_in_order` |
| 8 | Evidence on assessments | as 5, and as 7 |
| 9 | Control finding | AssuranceMesh `test_findings_close_with_evidence_and_acceptance_is_recorded_not_made` |
| | An activity is verified by someone else, one version at a time; what is due soon | `test_activities.py` |
| 10–12 | Gap, activities, risk | `test_9_to_12_gap_activity_and_risk` |
| 13, 14 | Analysis through the adapter; reference kept | `test_13_and_14_risk_analysis_goes_through_the_adapter_and_is_kept` (with a mock) |
| 15 | Dashboard | `test_15_the_dashboard_lists_what_needs_attention`, `test_dashboard.py` |
| 16 | Status export | `test_a_whole_flow_over_the_api` |
| 17 | Earlier versions | `test_17_history_shows_what_was_assessed_on_which_version`; AssuranceMesh `test_what_was_tested_and_concluded_stays_as_it_was` |
| 18 | Works without RiskMesh | `test_18_contractmesh_works_when_riskmesh_is_down` |
| 19 | Control assurance does not depend on contracts | AssuranceMesh `test_assurancemesh_does_not_depend_on_contractmesh_or_riskmesh` |
| 20 | Security controls tested | `test_api.py`, `test_backup_and_project_data.py`; what is missing is in [security.md](security.md) |

## Partly done, or not

| Requirement | State |
|---|---|
| ARC-001, section 19: control assurance inside ContractMesh | Deliberately not: a program of its own |
| UX: navigation between projects, contracts, requirements and so on | Desktop program: projects, requirements, contracts and their documents, mappings, gaps, risk links, milestones, activities, analysis requests, evidence, what needs attention, import: `test_gui.py` |
| Requirements from a workbook | Done, on the command line and in the desktop program: `test_import_requirements.py`. Not over the API |
| CM-007 project configuration | `settings` is kept but nothing reads it; commencement date and holidays are used |
| RM-003 control information to RiskMesh | Kept with the request and sent with it; RiskMesh records it with the run (not with a RiskMesh before 1.1) |
| CA-016, EV-010 history of an implementation and of evidence reviews | Done: `test_evidence_history.py`; an implementation's in AssuranceMesh, `test_implementation_history.py` |
| Requirements passed on to subcontractors, and their limits compared with ours | *Subcontractors* page, `contractmesh subcontractors`, `GET /projects/{project}/subcontractors`. Limits are written as figures by hand, on the requirement or in a column in Excel |
| CA-054 finding linked to remediation | Through a gap here that refers to the finding |
| Assessment assumptions as a field | Written in the rationale or limitations |
| SEC-006 TLS | By a proxy in front, set up as in [security.md](security.md#tls-a-proxy-in-front-of-serve); not tried with a real certificate |
| SEC-014 deletion | The audit log and backups keep what was recorded |
| PostgreSQL | Every test that uses a database also runs on PostgreSQL 16 in CI; `test_migrations.py` upgrades a 0.1.0 database there and on SQLite. Backup and restore are SQLite's: PostgreSQL has its own tools |
| Correcting a registered evidence reference | Done, with a reason, and what it was is kept: `test_evidence_history.py` |

## How it is tested

- **Rules** through the service, one test for each acceptance criterion, with invented data only.
- **The API**: every route has a role, refusals are logged, a whole flow.
- **Other programs**: mocks for the rules; `test_with_the_real_assurancemesh` runs the two together when AssuranceMesh
  is installed. It is skipped in CI. In the tests here RiskMesh's calculation is only met through the mock. On 22 December
  2026 the three programs were run together by hand over HTTP, with invented data: a real analysis was asked for and kept.
- **Destructive functions**: a project with a record in every table is exported, deleted and restored, and a test
  fails if a new table is not placed.
- **CI**: ruff, mypy and pytest on Python 3.10, 3.12, 3.13 and 3.15, the database tests on PostgreSQL 16, and known
  vulnerabilities in the dependencies.
