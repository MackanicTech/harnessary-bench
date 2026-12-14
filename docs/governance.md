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

## Reviewing a change that affects results

Anyone can review the public evidence or a proposed change. A comment with a
calculation, assumptions and limitations is useful without repository Write
access. Maintainers make the merge and release decisions separately.

1. **Define the claim before measuring.** Specify the intended use, exact
   task selection, budget, retry and failure policy, metric identity, direction
   and comparison group. List relevant affiliations and data rights.
2. **Check the expected answer.** A reviewer other than the author derives an
   answer from the specification, by hand or with a separate implementation.
   Include one ordinary example, a boundary and a case the validator should
   reject. Keep expected values independent of the code under review.
3. **Compare the same observations.** Record the baseline and candidate
   revisions. Check run and protocol identities, coverage, missing and failed
   cases, denominators, scores, ties and ordering. Investigate unexplained
   differences. Preserve old fixtures. A changed meaning needs a distinct
   protocol or comparison policy and separate standings.
4. **Record the decision.** Before promoting a change that affects public
   rankings, link the non-author assessment, checks on the final revision,
   remaining disagreements, compatibility decision and maintainer rationale.
   Revisit the assessment if a later edit changes the calculation. Keep
   unqualified comparisons experimental until the relevant evidence is ready.

For a reported result, state what the retained evidence supports. An arithmetic
check can confirm a score given the recorded observations. A summary alone may
support only a consistency check. Neither establishes the model or hardware.
For a new reproduction, agree on the stack, protocol, metric and tolerance before
collecting evidence. Preserve outcomes on both sides of that tolerance. See
[verification limits](verification.md) and [methodology](methodology.md).

If you find a public discrepancy, include the public result link, version,
expected and observed values, and the smallest shareable calculation. Keep
private material out of issues. Maintainers should identify the affected
cohort, document any correction and retain the previous interpretation for
historical comparisons.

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
