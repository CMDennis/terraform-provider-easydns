# Security policy

## Reporting a vulnerability

Use GitHub's private vulnerability reporting for this repository when it is
available. Otherwise contact the maintainer privately through the security
contact published on the repository profile. Do not open a public issue before
a fix is available.

Include the affected version, impact, a minimal sanitized reproduction, and any
suggested mitigation. Never send active EasyDNS credentials, Terraform state,
registrant contact data, or production domain details.

## Supported versions

Security fixes are provided for the latest released minor version. Pre-v1
versions may require upgrading to receive a fix. Release notes will identify
the first fixed version and any credential-rotation or state-remediation steps.

## Secrets and state

Provider credentials should come from environment variables or a secret
manager. Sensitive Terraform attributes are hidden in ordinary CLI output but
remain in state; use an encrypted, access-controlled backend.

## Privacy guardrails

[Install the hooks](CONTRIBUTING.md#privacy-checks) in each clone. They check
for workstation paths, personal email, credentials, private keys, Terraform
state, plans, variable files and configured private identifiers. Files over
8 MiB and ZIP archives are blocked. Review flagged changes locally and remove
sensitive content from every unpublished commit that includes it. If a
credential has been exposed, revoke or rotate it promptly.

The offline `--configure` command merges identifiers from standard input and
any exported `EASYDNS_API_TOKEN`, `EASYDNS_API_KEY` and `EASYDNS_USERNAME`
values. It stores lengths and SHA-256 fingerprints of raw, URL-encoded and
Base64 forms in `~/.config/easydns-terraform/privacy-fingerprints.json`
with owner-only permissions. Short values can be guessed from hashes.
Keep the fingerprint file private and outside Git. Rerun configuration to
add identifiers after account changes.

The scanner examines the selected snapshot and commits since the cleanup in
`c00b373`. Earlier releases retain their original history. Gitleaks separately
scans Git history for secrets. Pull requests use generic rules only. Main
pushes and release verification can also check private identifiers if a
maintainer provides the JSON as the Actions secret
`EASYDNS_PRIVACY_FINGERPRINTS`. Without it, those runs use generic rules.
Release verification also inspects annotated tag metadata before signing.

Local hooks can be bypassed. CI runs after upload and cannot prevent initial
disclosure. Review staged changes for unrecognized secrets and customer data
before committing.
