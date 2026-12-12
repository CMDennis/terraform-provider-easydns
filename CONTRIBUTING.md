# Contributing

Thank you for improving the EasyDNS provider. Keep pull requests focused and
include tests and documentation for user-visible behavior.

## Before opening a pull request

```shell
make check
make docs-check docs-validate
```

If installed, also run `make lint vuln`. Changes to release packaging should
pass `make release-check`.

Edit Registry content under `templates/` and Terraform snippets under
`examples/`; run `make docs` to update the generated `docs/` tree. Do not edit a
generated schema section directly.

Normal tests must not read EasyDNS credentials or contact the network. Add HTTP
contract fixtures for client changes and framework tests for schema or
lifecycle changes. Live acceptance testing is sandbox-only and uses the
separate, explicitly gated suites described in `docs/guides/testing.md`.

Never commit API credentials, Terraform state or plans, customer domains,
captured response bodies, or registrant contact data.

## Privacy checks

Use a GitHub noreply email for Git commits and tags. Use reserved example
domains in fixtures. Keep workstation paths, account names and customer
identifiers out of files, branch names, tag annotations and commit messages.

To enable the hooks in a full clone, use Python 3 and a private file outside
the repository with one identifier per line (4 to 1024 bytes). Include local
usernames and private domains. Supply the file through standard input.

```shell
python3 -B scripts/privacy.py --configure < "$PRIVATE_IDENTIFIER_FILE"
make install-hooks
```

The installer preserves existing custom hooks by stopping if it detects them.
In that case, integrate the three scripts from `.githooks/` into your hooks.
The checks read staged Git objects, inspect commit identities and messages,
and check outgoing commits, refs and annotated tags before a push. Installed
hooks fail if the private configuration is missing or invalid.

Run `make privacy` to test the scanner and check staged files and committed
history. Stage changes first so the checks see them. Run `make secrets-check`
to scan committed history with Gitleaks. See [SECURITY.md](SECURITY.md) for
private configuration and CI coverage.
