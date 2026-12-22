# Changelog

## Unreleased

### Added

- Projects, contracts, contract documents and their versions; suppliers, services, customers and
  agreements (moved here from RiskMesh, which reads them over the API).
- Requirements of six kinds, in a hierarchy, with versions, source references, interpretations,
  questions and their answers, applicability decisions and relationships.
- Mappings to AssuranceMesh controls, with coverage and rationale, replaced rather than changed.
- Compliance assessments of a requirement's version, resting on named evidence or control assessments.
- Evidence references with a review state and expiry; gaps of five kinds with closure criteria;
  milestones and activities with implementation and verification apart; deadlines in calendar or
  working days from the commencement date.
- Risk links and analysis requests to RiskMesh through an adapter, with a mock.
- A dashboard, a CSV status overview, an API (`/api/v1`) with tokens and roles, and a command line.
- An audit log with a hash chain (CoreMesh), with the caller, the user acted for and the correlation id.
