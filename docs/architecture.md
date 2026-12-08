# Public toolkit and hosted application

Harnessary Bench is the canonical source for the benchmark runner, portable
kit, SDK, registries, and shared deterministic verification/comparison code.
Mackanic Technologies operates the separate hosted Harnessary application.

## Public responsibilities

- Execute explicitly selected local measurements against a prepared endpoint.
- Freeze benchmark recipes, task scope, and source/protocol identities.
- Export bounded normalized results, evidence descriptors, and local reports.
- Validate schemas and supported evidence and metric calculations offline.
- Define comparison eligibility, metric identity, and ranking behavior.
- Build versioned distributions with source inventories and checksums.

The Python toolkit and JavaScript core share a repository and versioned
registry inputs. The base Python runner is usable without Node.js; full offline
verification uses the JavaScript core. Optional evaluators remain separate
installations with their own rights and execution requirements.

## Hosted responsibilities

The hosted application supplies discovery, account and attribution workflows,
submission review, persistence, sharing, and operational controls. Its database
and account adapters consume the public rules. Private submissions, personal
data, access credentials, signing secrets, review records, and deployment
operations are outside the public source repository.

This boundary does not rely on source secrecy as a security control. The public
toolkit is intended to run without service credentials, while hosted actions
enforce their own authorization and data controls.

## Release consumption

The site consumes a pinned core package and the corresponding reviewed kit
artifacts. Each dependency should be identified by version, source revision,
and content hashes. Packaging a reviewed public release for the application
must not create an independently edited private copy of the calculation rules.

Methodology changes originate in this repository, receive appropriate fixtures
and version changes, and reach the site through a new dependency pin. An older
result remains interpretable using its recorded source/protocol identities.

Public source code does not automatically make a private raw artifact or
restricted dataset redistributable. Release scope and data licenses are
documented separately in [third-party notices](../THIRD_PARTY_NOTICES.md).
