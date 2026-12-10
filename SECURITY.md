# Security Policy

## Scope

This project processes source code and metadata retrieved from GitHub repositories. Retrieved repository contents must be treated as untrusted data.

## Reporting a vulnerability

Please do not publish exploitable vulnerability details in a public issue. Use GitHub's private vulnerability reporting feature if it is enabled for this repository. Otherwise, contact the repository owner through a private channel.

Include the affected component, impact, reproduction steps, and any relevant logs that do not expose secrets or personal data.

## Secure processing requirements

- Never execute scripts, tests, build commands, package lifecycle hooks, or binaries from ingested repositories.
- Treat file names, file contents, metadata, and repository configuration as untrusted input.
- Prevent path traversal and unsafe symlink handling during extraction.
- Apply limits to repository size, file size, file count, and processing time.
- Do not log access tokens, credentials, or secret values.
- Scan candidate content for secrets and exclude findings from dataset output.
- Keep dependencies updated and review security advisories.
- Use least-privilege GitHub credentials.

## Data governance

Public accessibility is not a license grant. Record license evidence and apply an explicit reuse policy before including source code in distributable datasets.
