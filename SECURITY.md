# Security policy

## Report privately

Use this repository's **Security → Report a vulnerability** feature:

[Submit a private vulnerability report](https://github.com/MackanicTech/harnessary-bench/security/advisories/new)

Do not post exploit details, credentials, private prompts, personal data, or
unredacted artifacts in a public issue. If the private-report feature is not
available, use a private contact method explicitly listed by the repository
maintainers on their GitHub profiles. Do not publish sensitive details in an
issue while arranging contact. No response-time commitment is implied.

Include the public release/commit, affected component, minimal reproduction,
expected and observed behavior, and the potential impact. Use synthetic data
where possible. Specify whether the issue affects the local runner, verifier,
package, or the separate hosted service.

## Supported scope

Maintainers prioritize the latest public release and `main`. Older versions
can be needed to reproduce historical results, but retaining them is not a
promise to backport fixes. Release notes will identify a security-related
update and any effect on compatibility or evidence interpretation.

Report a suspected problem without testing it against other people's systems
or private submissions. This policy is a reporting channel, not authorization
to access data, exhaust resources, or bypass service controls.

## Execution boundaries

The base toolkit makes the selected model requests and writes local artifacts.
Upstream adapters can execute separately installed evaluators, prepared code
scorers, or configured environments; review the
[upstream guide](docs/benchmark-upstream.md) before running them. Their resource
and environment boundaries are not a general sandbox certification.

Full offline verification parses and checks supplied result data. A successful
check is not proof that the claimed model, hardware, or experiment existed.
See [verification scope](docs/verification.md) for the distinction between
consistency checks, key attribution, and independent execution.
