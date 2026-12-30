# Contributing to Hoardling3D

Thanks for helping! Bug reports and feature requests are welcome: use **Support → Report a Bug or Request a Feature…** in the app, or open an issue on GitHub.

Pull requests are welcome too. Before you send one:

- Run the smoke test: `.venv/bin/python tests/test_smoke.py` (on Windows, `.venv\Scripts\python tests\test_smoke.py`). It should print `ALL OK`.
- Keep changes focused. One fix or feature per pull request is easiest to review.
- Changes to `setup.sh`, `setup.bat`, `run.sh`, `run.bat`, `tools/`, `requirements.txt` or `.github/` run on other people's computers, so they get an extra-careful review. Please explain why they're needed.

## Commit messages

Versions are worked out automatically from commit messages, so each commit message starts with a type
([Conventional Commits](https://www.conventionalcommits.org/)):

| Start the message with | For | New version |
|---|---|---|
| `fix: ` | a bug fix | 0.1.0 → 0.1.1 |
| `feat: ` | a new feature | 0.1.0 → 0.2.0 |
| `feat!: ` or a `BREAKING CHANGE:` line in the body | a change that breaks existing libraries or settings | 0.x: 0.1.0 → 0.2.0; from 1.0: 1.0.0 → 2.0.0 |
| `docs: `, `test: `, `ci: `, `chore: `, `refactor: `, `style: `, `build: ` | everything else | none |
| `perf: ` | a speed-up | like `fix:` |

For example: `feat: sort models by print time` or `fix: keep tags when a drive is renamed`. An optional
scope goes in brackets: `fix(search): match words inside PDFs`.

When commits that call for a new version reach `main`, the Release workflow updates the version number
and [CHANGELOG.md](CHANGELOG.md), tags the commit (e.g. `v0.2.0`) and publishes a GitHub Release. When a pull
request is squash-merged, its title becomes the commit message, so give the title a type too.

## Contributor agreement

Hoardling3D is licensed under the [PolyForm Shield License 1.0.0](LICENSE.md), and its author may offer it under other terms in the future, including an open-source license or a commercial one. To keep that possible, every contribution comes with this agreement.

By submitting a contribution (code, documentation, artwork or anything else) to this project, you agree that:

1. You grant Jim Callahan, and anyone he transfers the project to, a perpetual, worldwide, non-exclusive, royalty-free, irrevocable license to use, copy, modify, distribute, sublicense and relicense your contribution, under any terms, including open-source and commercial licenses.
2. You grant the same people a license to any patent claims you can license that your contribution would otherwise infringe, on the same terms.
3. The contribution is your own work, or you otherwise have the right to submit it under this agreement, and your employer (if you have one) has no claim to it or has agreed to this.
4. You keep the copyright in your contribution. This agreement only gives the rights above; it doesn't transfer ownership.

Opening a pull request means you accept this agreement for that contribution.
