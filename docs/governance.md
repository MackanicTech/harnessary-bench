# Governance and contribution decisions

Harnessary Bench is maintained by Mackanic Technologies, which also operates
the hosted Harnessary index. Public contributors can propose code, benchmark,
documentation, and methodology changes through issues and pull requests.

Maintainers decide which changes are merged and released. Open-source licensing
does not imply independent certification, ownership by an upstream benchmark
organization, or automatic acceptance of a submitted result into the hosted
index.

## Methodology changes

A proposal should identify the problem, intended use case, precise protocol,
expected artifacts, metric definitions, failure behavior, comparison identity,
and compatibility impact. Include the upstream source/version and data terms
for an adapter. Distinguish a native upstream evaluation from a diagnostic
subset, conversion, or scoring-only path.

Maintainers review whether the implementation supports the proposed claims,
whether its scope can be reproduced, and whether the required tests and notices
are present. The review and release notes should retain disagreements and known
limitations relevant to interpretation. Changing methodology requires an
explicit versioning decision, rather than retroactively redefining old results.

## Conflicts and attribution

Disclose a material affiliation when proposing or interpreting a comparison
that directly concerns your employer, product, or paid engagement. Such an
affiliation does not disqualify a contribution; it supplies context for review.
Benchmarks and fixes should be evaluated against the published methodology.

Contribution credit is retained through public commits and pull requests.
Results submitted to the hosted index follow its separate account, attribution,
consent, and review workflows. A code contribution does not grant an automatic
verification designation or publication privilege.

## Scope and support

The repository is the contribution surface for the toolkit and methodology.
Use the issue templates to provide a focused reproduction or adapter proposal.
Maintainers may decline requests outside the supported scope or resource budget.
See [CONTRIBUTING.md](../CONTRIBUTING.md), [SECURITY.md](../SECURITY.md), and
[CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md).
