# Instructions for contributors and coding agents

This is Harnessary's public benchmark, SDK, and verification repository. The
hosted application is maintained separately. Keep public artifacts limited to
reviewed source, methodology, shareable fixtures, and required attribution.

## Scope and behavior

- Preserve metric meanings, protocol identities, task coverage, failure
  denominators, and explicit upload consent.
- Keep the local measurement and offline verification paths usable without a
  Harnessary account.
- Do not invent benchmark results, hardware identity, source revisions, or
  independent-verification claims.
- Keep deterministic verification and comparison rules in the public core;
  downstream applications consume a versioned release.
- Preserve upstream licenses and the CC-BY-SA-4.0 ARC data exception. See
  THIRD_PARTY_NOTICES.md before adding datasets or copied code.
- Do not add credentials, private prompts/results, account data, production
  deployment identifiers, or private application history.

## Validation and resources

Use focused local validation for the behavior changed. GitHub Actions must
remain manual-only: no push, pull-request, or scheduled triggers. Do not launch
heavy remote validation, live model runs, Docker qualification, or paid services
unless explicitly requested. Documentation changes do not require expensive
builds. State untested dependencies and hardware limits accurately.

Read CONTRIBUTING.md and relevant protocol documentation before making a
methodology change. Update versioning and fixtures when meaning or comparison
compatibility changes.
