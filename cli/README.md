# Context-Ly

**Build focused repository context for AI coding assistants.**

[![PyPI version](https://img.shields.io/pypi/v/contextly)](https://pypi.org/project/contextly/)
[![Python 3.9–3.12](https://img.shields.io/badge/python-3.9%20%E2%80%93%203.12-3776AB)](https://pypi.org/project/contextly/)
[![CLI tests](https://github.com/vutikurishanmukha9/Contextly/actions/workflows/test.yml/badge.svg)](https://github.com/vutikurishanmukha9/Contextly/actions/workflows/test.yml)

Contextly maps your repository, traces which code depends on a file or symbol, and gathers the relevant source, tests, and team conventions into a prompt you can give to your AI assistant. Analysis and prompt generation run locally.

[Quick start](#quick-start) · [Review a change](#review-a-change) · [Command reference](#command-reference) · [Changelog](https://github.com/vutikurishanmukha9/Contextly/blob/main/cli/CHANGELOG.md)

## Quick start

Install with pip. Contextly requires Python **3.9–3.12**.

```bash
python -m pip install contextly
```

If you use uv, run `uv tool install contextly`.

From your repository root, run these three commands.

```bash
contextly init --quick
contextly analyze
contextly pack . --max-tokens 16000
```

`analyze` writes `PROJECT_CONTEXT.md` with the project structure, likely entry points, and import hubs. `pack` saves a Markdown pack in `.contextly/packs/` and copies the combined architecture and pack to your clipboard when available. Use `contextly --help` to explore all five commands.

## Review a change

Use **focused packing** to build a review prompt around changes in a Git repository. This workflow and symbol-level impact require **Contextly 1.1.2 or newer**. See the [changelog](https://github.com/vutikurishanmukha9/Contextly/blob/main/cli/CHANGELOG.md) for release status.

```bash
contextly pack --diff-base HEAD --task "Review retry logic" --max-prompt-tokens 8000 --stdout > review.md
```

- **Choose a base.** `HEAD` compares your working tree with the current commit. Use an earlier local commit or ref to include committed changes. The comparison includes eligible staged, unstaged, and untracked files.
- **Set a budget.** `--max-prompt-tokens` covers the complete prompt, including architecture, conventions, and framing. Focused mode defaults to 16,000 tokens when you omit this option.
- **Check the evidence.** The prompt selects changed definitions or diff hunks, related code, and tests. In `.contextly/packs/`, Contextly saves the `*.prompt.md` and a `*.selection.json` manifest with selected and excluded ranges, reasons, deleted paths, and cache statistics. Add `--explain-selection` to print the manifest path to stderr while keeping the prompt alone in `review.md`.

## Command reference

| Command | Use it to |
| --- | --- |
| [`init`](#init) | Detect your stack and create reusable packing profiles. |
| [`analyze`](#analyze) | Map the architecture, inspect large files, and find dependency hubs. |
| [`pack`](#pack) | Export repository context for a directory, task, or Git change. |
| [`impact`](#impact) | Trace dependents of a file or symbol, or explain a domain. |
| [`memory`](#memory) | Store, discover, and share team conventions. |

Run `contextly <command> --help` for the full option list. Paths and profile names in the examples are illustrative.

### `init`

Create `.contextly/config.yaml` with profiles based on the detected stack. Use `--quick` for non-interactive setup and `--force` to reinitialize an existing configuration.

```bash
contextly init --quick
```

### `analyze`

Generate `PROJECT_CONTEXT.md` and save the architecture graph in `.contextly/repository.json`. The combined graph and context are also available in `.contextly/analysis.json`. Pass a directory to scope the analysis.

```bash
contextly analyze --summary
contextly analyze --stats
contextly analyze src --inspect --top 10
contextly analyze --model claude
```

Use `--summary` for entry points and hubs, `--stats` for repository health metrics, and `--inspect` for the largest files. Architecture output defaults to the ChatGPT format. Use `--format json` for scripts.

### `pack`

Pack a directory or a saved profile. The standard pack includes file structure and signatures. Add `--raw` to include source bodies or `--standalone` to omit the architecture layer from the exported prompt.

```bash
contextly pack src/auth --name auth-module
contextly pack --profile frontend
contextly pack src/auth --stdout > auth-context.md
```

| Option | What it limits |
| --- | --- |
| `--max-tokens` | The saved pack. The architecture added during standard export is outside this budget. |
| `--max-prompt-tokens` | The complete focused prompt. Use it with a Git base or on its own. |

Contextly labels counts as estimates when a local `cl100k_base` tokenizer is unavailable. Python 3.9 uses estimates by default. Use `--strict-prompt-budget` to require an exact count from the local tokenizer. For automation, use `--stdout` for the prompt, `--format json` for pack metadata, or `--env` for a POSIX shell assignment.

### `impact`

Trace affected files and symbols through the static dependency graph for Python, JavaScript, and TypeScript. In symbol-level JSON output, dependency chains include source locations when available. Dynamic dispatch and some runtime imports may be unresolved.

```bash
contextly impact src/auth/session.py --visual
contextly impact "src/auth/session.py::refresh_session" --format json
contextly impact auth --explain --no-clipboard
```

### `memory`

List saved conventions, add a rule, or review suggestions discovered in the codebase.

```bash
contextly memory
contextly memory --learn "Use an async session for database queries" --category Database
contextly memory --auto
```

Add `--apply-all` to `--auto` to save all suggestions non-interactively. Use `--delete <id>` to remove a rule, or `--clear` to remove all saved rules. Track `.contextly/memory/rules.yaml` in Git to share conventions with your team.

## Local operation and configuration

- **Source selection.** Analysis, packs, and impact use root and nested `.gitignore` and `.contextlyignore` files. Nested rules apply in their own directories. Memory discovery can inspect ignored monorepo packages while skipping common dependency, build, and sensitive directories.
- **Clipboard.** Use `--no-clipboard` with `pack` or `impact --explain` to save the result without copying it. Clipboard access is disabled in CI.
- **Compatibility.** The legacy `export`, `explain`, `stats`, `summary`, `inspect`, `learn`, and `discover` commands remain available as hidden aliases.

## Project resources

| Resource | What you’ll find |
| --- | --- |
| [Changelog](https://github.com/vutikurishanmukha9/Contextly/blob/main/cli/CHANGELOG.md) | New features, fixes, and compatibility changes. |
| [Context quality benchmark](https://github.com/vutikurishanmukha9/Contextly/blob/main/docs/context-quality.md) | Reproducible Python and TypeScript comparisons for focused packing. |
| [Codebase map](https://github.com/vutikurishanmukha9/Contextly/blob/main/docs/codebase-map.md) | The CLI components and how they fit together. |
| [Audit and release checklist](https://github.com/vutikurishanmukha9/Contextly/blob/main/docs/audit-and-release.md) | Known limitations and release verification. |
| [Security policy](https://github.com/vutikurishanmukha9/Contextly/blob/main/SECURITY.md) | How to report a vulnerability privately. |

## License

Contextly is proprietary and distributed under the [Contextly End-User License Agreement](https://github.com/vutikurishanmukha9/Contextly/blob/main/LICENSE).
