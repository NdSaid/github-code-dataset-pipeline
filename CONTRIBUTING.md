# Contributing

## Development principles

- Keep components small, modular, and independently testable.
- Prefer explicit types and clear interfaces.
- Preserve source provenance and reproducibility.
- Treat all ingested repository content as untrusted input.
- Do not execute code or build steps from ingested repositories.
- Add tests for behavior changes and bug fixes.
- Keep documentation aligned with implementation.

## Local setup

The project targets Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest
```

## Code conventions

- Use English for source code, comments, documentation, commit messages, and issue discussions.
- Follow PEP 8 and use type hints for public interfaces.
- Keep functions focused and avoid hidden side effects.
- Do not commit credentials, tokens, cloned repositories, or generated datasets.
- Prefer deterministic behavior and explicit configuration.

## Changes

1. Create a focused branch.
2. Implement the change with relevant tests.
3. Run the test suite and configured quality checks.
4. Update documentation when behavior or interfaces change.
5. Open a pull request describing motivation, implementation, testing, and any operational or data-governance impact.

## Commit messages

Use concise, imperative commit messages. Conventional Commit prefixes are encouraged, for example:

- `feat(discovery): add repository search client`
- `fix(ingestion): handle interrupted downloads`
- `test(parser): cover malformed source files`
- `docs(architecture): clarify dataset provenance`

## Dataset and license governance

Do not assume that a public repository can be redistributed or used for dataset creation. License evidence and eligibility decisions must be recorded. Do not add source-code samples to fixtures unless their reuse terms are appropriate and documented.

## Licensing contributions

Contributions to this project are licensed under the Apache License 2.0, the same terms as the project. By submitting a contribution for inclusion, you agree to license it under those terms. No separate contributor license agreement is required.
