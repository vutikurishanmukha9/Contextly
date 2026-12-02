# Contextly codebase map

Contextly has a Python CLI distributed on PyPI and a Vite/React documentation site. The Python CLI runs locally. The website shows installation and usage examples.

## How the CLI works

1. The Typer entry point dispatches a command. Contextly resolves the project root and loads configuration from `.contextly/config.yaml`.
2. Analysis walks eligible paths, extracts Python and TypeScript behaviors, assembles the dependency graph, and runs scanners. It writes `.contextly/repository.json` and `PROJECT_CONTEXT.md`.
3. Packing ranks source files, writes raw excerpts or structural summaries, and publishes a Markdown pack under `.contextly/packs/`. Clipboard and shell output can fuse the pack with `PROJECT_CONTEXT.md`.
4. Impact analyzes reverse graph edges. Explanation uses saved graph knowledge. Memory stores project conventions in `.contextly/memory/rules.yaml`.
5. The release workflow builds a wheel and source distribution from `cli/`, checks them, and transfers the checked artifacts to the publishing job.

The inventory includes source and configuration intended for version control. Local caches, dependencies, generated context, and ignored legacy frontend files are workspace state.

## Repository and delivery files

| File | Responsibility |
| --- | --- |
| [`.contextlyignore`](../.contextlyignore) | Project-level exclusions when Contextly analyzes or packs this repository. |
| [`.gitignore`](../.gitignore) | Repository-wide exclusions for dependencies, builds, environments, and generated context. |
| [`.github/workflows/frontend-ci.yml`](../.github/workflows/frontend-ci.yml) | Installs web dependencies and runs the advisory audit, lint, TypeScript checks, build, and tests. |
| [`.github/workflows/publish.yml`](../.github/workflows/publish.yml) | Validates a published release tag, builds and tests distributions, and uploads the verified artifacts using PyPI Trusted Publishing. |
| [`.github/workflows/test.yml`](../.github/workflows/test.yml) | Runs CLI tests across the Python matrix and checks distribution metadata. |
| [`LICENSE`](../LICENSE) | The repository’s Contextly End-User License Agreement. |
| [`README.md`](../README.md) | Project overview, install steps, command examples, and licensing information. |
| [`SECURITY.md`](../SECURITY.md) | Security reporting and disclosure instructions. |
| [`coverage_tmp.txt`](../coverage_tmp.txt) | A historical coverage report checked into Git. |
| [`cli/CHANGELOG.md`](../cli/CHANGELOG.md) | CLI release history and changes queued for version 1.1.2. |
| [`cli/LICENSE`](../cli/LICENSE) | Packaged copy of the root EULA, shipped in both distributions. |
| [`cli/MANIFEST.in`](../cli/MANIFEST.in) | Includes the changelog and test fixture module in the source distribution. |
| [`cli/README.md`](../cli/README.md) | Markdown rendered as the package’s PyPI description. |
| [`cli/pyproject.toml`](../cli/pyproject.toml) | Setuptools build configuration, Python compatibility, project metadata, dependencies, and console entry point. |
| [`cli/uv.lock`](../cli/uv.lock) | Resolved Python dependency versions and distribution hashes. |
| [`docs/codebase-map.md`](../docs/codebase-map.md) | This architecture map and file-by-file repository inventory. |
| [`docs/audit-and-release.md`](../docs/audit-and-release.md) | Audit findings, implemented fixes, remaining work, and release verification. |
| [`docs/context-quality.md`](../docs/context-quality.md) | Equal-budget fixture benchmark, results, and reproduction instructions. |

## Python CLI and engines

| File | Responsibility |
| --- | --- |
| [`cli/contextly/__init__.py`](../cli/contextly/__init__.py) | Marks the Python package. |
| [`cli/contextly/__main__.py`](../cli/contextly/__main__.py) | Calls the CLI when invoked as python -m contextly. |
| [`cli/contextly/main.py`](../cli/contextly/main.py) | Registers Typer commands and the version flag, reports diagnostics, and writes crash logs and command transcripts. |
| [`cli/contextly/commands/__init__.py`](../cli/contextly/commands/__init__.py) | Marks the command package. |
| [`cli/contextly/commands/analyze.py`](../cli/contextly/commands/analyze.py) | Routes analysis, statistics, inspection, and summary modes and renders human-readable or JSON output. |
| [`cli/contextly/commands/discover.py`](../cli/contextly/commands/discover.py) | Lists statically detected project conventions. |
| [`cli/contextly/commands/explain.py`](../cli/contextly/commands/explain.py) | Exports an architectural-domain prompt through the legacy explain alias. |
| [`cli/contextly/commands/export.py`](../cli/contextly/commands/export.py) | Fuses a saved pack with repository intelligence and supports clipboard and shell output. |
| [`cli/contextly/commands/impact.py`](../cli/contextly/commands/impact.py) | Reports dependents, visualizes risk levels, or exports a domain explanation. |
| [`cli/contextly/commands/init.py`](../cli/contextly/commands/init.py) | Initializes the project and presents detected languages, frameworks, and profiles. |
| [`cli/contextly/commands/inspect.py`](../cli/contextly/commands/inspect.py) | Reports file sizes from the project or selected directory. |
| [`cli/contextly/commands/learn.py`](../cli/contextly/commands/learn.py) | Runs convention discovery and stores selected patterns through the legacy learn command. |
| [`cli/contextly/commands/memory.py`](../cli/contextly/commands/memory.py) | Lists, discovers, and stores conventions in the project memory vault. |
| [`cli/contextly/commands/pack.py`](../cli/contextly/commands/pack.py) | Validates profiles and targets, runs the packer, and selects console, JSON, shell, or clipboard output. |
| [`cli/contextly/commands/stats.py`](../cli/contextly/commands/stats.py) | Builds a graph, runs metric providers, measures resource use, and renders health statistics. |
| [`cli/contextly/commands/summary.py`](../cli/contextly/commands/summary.py) | Reports graph scale, likely entry points, domains, and dependency hubs. |
| [`cli/contextly/core/__init__.py`](../cli/contextly/core/__init__.py) | Marks the application engine package. |
| [`cli/contextly/core/analyzer/__init__.py`](../cli/contextly/core/analyzer/__init__.py) | Marks the analyzer package. |
| [`cli/contextly/core/analyzer/engine.py`](../cli/contextly/core/analyzer/engine.py) | Collects paths, hashes file metadata, runs graph and scanner pipelines, and writes repository.json and PROJECT_CONTEXT.md. |
| [`cli/contextly/core/analyzer/snapshot.py`](../cli/contextly/core/analyzer/snapshot.py) | Defines the coherent graph and rendered context bundle and validates its storage path. |
| [`cli/contextly/core/diagnostics.py`](../cli/contextly/core/diagnostics.py) | Collects thread-safe diagnostics from scanners and engines and reports them on stderr. |
| [`cli/contextly/core/discovery/__init__.py`](../cli/contextly/core/discovery/__init__.py) | Marks the discovery package. |
| [`cli/contextly/core/discovery/engine.py`](../cli/contextly/core/discovery/engine.py) | Walks files or supplied paths, applies weighted rules, and collects bounded evidence. |
| [`cli/contextly/core/discovery/registry.py`](../cli/contextly/core/discovery/registry.py) | Holds registered rule sets for discovery. |
| [`cli/contextly/core/discovery/rules/base.py`](../cli/contextly/core/discovery/rules/base.py) | Defines discovery rule interfaces and the result model. |
| [`cli/contextly/core/discovery/rules/path.py`](../cli/contextly/core/discovery/rules/path.py) | Matches path regular expressions and scores supporting evidence. |
| [`cli/contextly/core/explainer/engine.py`](../cli/contextly/core/explainer/engine.py) | Reads saved graph knowledge and emits the selected domain’s structural prompt. |
| [`cli/contextly/core/exporter/__init__.py`](../cli/contextly/core/exporter/__init__.py) | Marks the exporter package. |
| [`cli/contextly/core/exporter/engine.py`](../cli/contextly/core/exporter/engine.py) | Reads a saved pack plus repository intelligence and writes a fused export before optional clipboard copy. |
| [`cli/contextly/core/graph/assembler.py`](../cli/contextly/core/graph/assembler.py) | Registers file and entity nodes and resolves imports, calls, inheritance, and return types. |
| [`cli/contextly/core/graph/builder.py`](../cli/contextly/core/graph/builder.py) | Discovers supported source files, schedules parser workers, stages parse results, and assembles and validates the graph. |
| [`cli/contextly/core/graph/cluster.py`](../cli/contextly/core/graph/cluster.py) | Groups graph nodes into named architectural domains. |
| [`cli/contextly/core/graph/insights.py`](../cli/contextly/core/graph/insights.py) | Finds likely entry points and ranks import hubs for summaries and generated context. |
| [`cli/contextly/core/graph/index.py`](../cli/contextly/core/graph/index.py) | Persists parser results keyed by file content, parser version, and configuration inputs. |
| [`cli/contextly/core/graph/parsers/base.py`](../cli/contextly/core/graph/parsers/base.py) | Defines the parser interface and validated intermediate records for files, entities, fields, and methods. |
| [`cli/contextly/core/graph/parsers/python.py`](../cli/contextly/core/graph/parsers/python.py) | Extracts Python imports, symbols, signatures, and calls with the standard-library AST. |
| [`cli/contextly/core/graph/parsers/registry.py`](../cli/contextly/core/graph/parsers/registry.py) | Associates extensions with thread-local parser instances. |
| [`cli/contextly/core/graph/parsers/tsconfig.py`](../cli/contextly/core/graph/parsers/tsconfig.py) | Resolves imports using the nearest TypeScript config, local inheritance, and package-relative aliases. |
| [`cli/contextly/core/graph/parsers/typescript.py`](../cli/contextly/core/graph/parsers/typescript.py) | Extracts TypeScript and JavaScript syntax and resolves path aliases using Tree-sitter and tsconfig. |
| [`cli/contextly/core/graph/validator.py`](../cli/contextly/core/graph/validator.py) | Removes dangling edges and reports duplicate symbols, disconnected entities, and cycles. |
| [`cli/contextly/core/impact/engine.py`](../cli/contextly/core/impact/engine.py) | Traverses reverse dependency edges and returns files and symbols grouped by distance and risk. |
| [`cli/contextly/core/initializer/__init__.py`](../cli/contextly/core/initializer/__init__.py) | Marks the initializer package. |
| [`cli/contextly/core/initializer/engine.py`](../cli/contextly/core/initializer/engine.py) | Creates project configuration and the working directories, and detects stack and profile candidates. |
| [`cli/contextly/core/inspector/__init__.py`](../cli/contextly/core/inspector/__init__.py) | Marks the inspector package. |
| [`cli/contextly/core/inspector/engine.py`](../cli/contextly/core/inspector/engine.py) | Walks eligible repository files and sorts them by size. |
| [`cli/contextly/core/learner/__init__.py`](../cli/contextly/core/learner/__init__.py) | Marks the learner package. |
| [`cli/contextly/core/learner/engine.py`](../cli/contextly/core/learner/engine.py) | Ranks discovered conventions and hands selected patterns to the memory vault. |
| [`cli/contextly/core/memory/__init__.py`](../cli/contextly/core/memory/__init__.py) | Exports the memory engine. |
| [`cli/contextly/core/memory/engine.py`](../cli/contextly/core/memory/engine.py) | Loads, validates, locks, backs up, and atomically updates the YAML rule vault. |
| [`cli/contextly/core/metrics/__init__.py`](../cli/contextly/core/metrics/__init__.py) | Exports metric providers for command use. |
| [`cli/contextly/core/metrics/base.py`](../cli/contextly/core/metrics/base.py) | Defines the metric provider interface and report row schema. |
| [`cli/contextly/core/metrics/providers.py`](../cli/contextly/core/metrics/providers.py) | Computes topology, resolution, validation, complexity, health, modularity, and maintainability metrics. |
| [`cli/contextly/core/packer/__init__.py`](../cli/contextly/core/packer/__init__.py) | Marks the packer package. |
| [`cli/contextly/core/packer/changes.py`](../cli/contextly/core/packer/changes.py) | Reads local Git change status, renames, and line ranges. |
| [`cli/contextly/core/packer/compression.py`](../cli/contextly/core/packer/compression.py) | Implements Python AST body stripping and language-aware compression strategies. |
| [`cli/contextly/core/packer/engine.py`](../cli/contextly/core/packer/engine.py) | Selects eligible files, formats raw or structural sections, measures a token budget, and publishes the Markdown pack. |
| [`cli/contextly/core/packer/formatter.py`](../cli/contextly/core/packer/formatter.py) | Renders extracted entities and fallback file metadata into compact text. |
| [`cli/contextly/core/packer/focused.py`](../cli/contextly/core/packer/focused.py) | Renders and budgets the full focused prompt, then writes it and its selection manifest. |
| [`cli/contextly/core/packer/ranking.py`](../cli/contextly/core/packer/ranking.py) | Ranks files using path priorities and optional task relevance. |
| [`cli/contextly/core/packer/relevance.py`](../cli/contextly/core/packer/relevance.py) | Scores lexical task matches and propagates relevance across graph relationships. |
| [`cli/contextly/core/packer/selection.py`](../cli/contextly/core/packer/selection.py) | Ranks changed definitions, related symbols, tests, and import references for focused packing. |
| [`cli/contextly/generators/__init__.py`](../cli/contextly/generators/__init__.py) | Marks the context-generator package. |
| [`cli/contextly/generators/base.py`](../cli/contextly/generators/base.py) | Provides the shared README excerpt, project tree, and generator contract. |
| [`cli/contextly/generators/chatgpt.py`](../cli/contextly/generators/chatgpt.py) | Renders a Markdown project context document. |
| [`cli/contextly/generators/claude.py`](../cli/contextly/generators/claude.py) | Renders project context with Claude-oriented XML sections. |
| [`cli/contextly/generators/registry.py`](../cli/contextly/generators/registry.py) | Registers and selects a context generator by model. |
| [`cli/contextly/scanners/__init__.py`](../cli/contextly/scanners/__init__.py) | Exports common scanner classes. |
| [`cli/contextly/scanners/architecture.py`](../cli/contextly/scanners/architecture.py) | Matches evidence for architectural patterns and combines it with detected graph domains. |
| [`cli/contextly/scanners/base.py`](../cli/contextly/scanners/base.py) | Defines the scanner interface and scan error. |
| [`cli/contextly/scanners/capabilities.py`](../cli/contextly/scanners/capabilities.py) | Detects repository capabilities from path evidence and available graph nodes. |
| [`cli/contextly/scanners/dependencies.py`](../cli/contextly/scanners/dependencies.py) | Finds and parses npm and Python manifests and recursively follows local requirements includes. |
| [`cli/contextly/scanners/framework.py`](../cli/contextly/scanners/framework.py) | Infers supported frameworks from dependency names. |
| [`cli/contextly/scanners/language.py`](../cli/contextly/scanners/language.py) | Counts recognized extensions and determines the primary language. |
| [`cli/contextly/scanners/patterns.py`](../cli/contextly/scanners/patterns.py) | Infers project conventions from paths and dependency signals. |
| [`cli/contextly/scanners/registry.py`](../cli/contextly/scanners/registry.py) | Runs scanner stages and passes earlier results into dependent stages. |
| [`cli/contextly/types/__init__.py`](../cli/contextly/types/__init__.py) | Marks the shared data model package. |
| [`cli/contextly/types/models.py`](../cli/contextly/types/models.py) | Defines Pydantic schemas for scan results, memory, architecture, and the knowledge graph. |
| [`cli/contextly/utils/__init__.py`](../cli/contextly/utils/__init__.py) | Marks the utilities package. |
| [`cli/contextly/utils/config.py`](../cli/contextly/utils/config.py) | Loads project YAML and validates depth, profiles, stack, and pack settings. |
| [`cli/contextly/utils/console.py`](../cli/contextly/utils/console.py) | Provides Rich stdout and stderr consoles and the shared clipboard policy. |
| [`cli/contextly/utils/constants.py`](../cli/contextly/utils/constants.py) | Defines default exclusions and sensitive path names. |
| [`cli/contextly/utils/exceptions.py`](../cli/contextly/utils/exceptions.py) | Defines project, validation, configuration, and memory-vault errors. |
| [`cli/contextly/utils/fs.py`](../cli/contextly/utils/fs.py) | Finds the nearest project root from Contextly or Git markers. |
| [`cli/contextly/utils/ignore.py`](../cli/contextly/utils/ignore.py) | Applies default exclusions and scoped Git and Contextly ignore rules. |
| [`cli/contextly/utils/io.py`](../cli/contextly/utils/io.py) | Writes files atomically and names exported command results, with Windows long-path handling. |
| [`cli/contextly/utils/paths.py`](../cli/contextly/utils/paths.py) | Resolves symlinks and enforces repository boundaries for paths and source files. |
| [`cli/contextly/utils/payload.py`](../cli/contextly/utils/payload.py) | Escapes embedded context delimiters and wraps a pack with its architecture layer. |
| [`cli/contextly/utils/validation.py`](../cli/contextly/utils/validation.py) | Validates directory arguments and project initialization. |
| [`cli/contextly/utils/walker.py`](../cli/contextly/utils/walker.py) | Walks repository trees with depth limits and pruning predicates. |

## Python tests

| File | Responsibility |
| --- | --- |
| [`cli/tests/conftest.py`](../cli/tests/conftest.py) | Creates temporary CLI repositories and replaces pools and Rich spinners for predictable tests. |
| [`cli/tests/test_analyze.py`](../cli/tests/test_analyze.py) | Exercises the analyze command’s formats, output files, validation, and errors. |
| [`cli/tests/test_cluster.py`](../cli/tests/test_cluster.py) | Checks graph domain grouping and clustering fallbacks. |
| [`cli/tests/test_compression.py`](../cli/tests/test_compression.py) | Tests Python and TypeScript compression and unsupported inputs. |
| [`cli/tests/test_core.py`](../cli/tests/test_core.py) | Exercises initialization, analysis, and discovery engines together. |
| [`cli/tests/test_coverage_gap.py`](../cli/tests/test_coverage_gap.py) | Covers strict manifest errors and bounded packing. |
| [`cli/tests/test_coverage_gap2.py`](../cli/tests/test_coverage_gap2.py) | Covers nested requirements and dependency parser error branches. |
| [`cli/tests/test_coverage_gap_3.py`](../cli/tests/test_coverage_gap_3.py) | Covers pack behavior with tight token budgets. |
| [`cli/tests/test_coverage_gap_4.py`](../cli/tests/test_coverage_gap_4.py) | Covers normal packs, exclusions, and unreadable files. |
| [`cli/tests/test_coverage_gap_5.py`](../cli/tests/test_coverage_gap_5.py) | Covers source encodings, parsing failures, timeouts, and temporary-file cleanup. |
| [`cli/tests/test_coverage_main.py`](../cli/tests/test_coverage_main.py) | Checks transcript persistence and crash logger fallbacks. |
| [`cli/tests/test_discover.py`](../cli/tests/test_discover.py) | Covers convention discovery and path pattern matching. |
| [`cli/tests/test_discover_extended.py`](../cli/tests/test_discover_extended.py) | Checks discovery rule evaluation, output models, and evidence scoring. |
| [`cli/tests/test_explain_cmd.py`](../cli/tests/test_explain_cmd.py) | Checks the legacy explain command, result writing, and clipboard options. |
| [`cli/tests/test_explainer.py`](../cli/tests/test_explainer.py) | Checks domain prompt construction and invalid repository knowledge. |
| [`cli/tests/test_export.py`](../cli/tests/test_export.py) | Checks fused exports, escaping, read and write failures, clipboard, and shell output. |
| [`cli/tests/test_formatter.py`](../cli/tests/test_formatter.py) | Checks structural pack formatting and metadata fallback. |
| [`cli/tests/test_fs.py`](../cli/tests/test_fs.py) | Tests project-root discovery and filesystem fallback behavior. |
| [`cli/tests/test_fs_paths.py`](../cli/tests/test_fs_paths.py) | Checks symlink resolution and repository path validation. |
| [`cli/tests/test_focused_workflows.py`](../cli/tests/test_focused_workflows.py) | Tests Git changes, scoped call resolution, precise budgets, cache invalidation, and coherent analysis publication. |
| [`cli/tests/test_generators.py`](../cli/tests/test_generators.py) | Checks model selection, project tree generation, and generated prompts. |
| [`cli/tests/test_graph.py`](../cli/tests/test_graph.py) | Tests graph assembly, source imports, TypeScript aliases, and domain clustering. |
| [`cli/tests/test_graph_extended.py`](../cli/tests/test_graph_extended.py) | Exercises graph relationships and expanded validation cases. |
| [`cli/tests/test_impact.py`](../cli/tests/test_impact.py) | Checks reverse dependencies, risk groups, and CLI errors. |
| [`cli/tests/test_impact_export_coverage.py`](../cli/tests/test_impact_export_coverage.py) | Exercises impact and export command and engine error paths. |
| [`cli/tests/test_init.py`](../cli/tests/test_init.py) | Tests project initialization, existing configuration, errors, and version output. |
| [`cli/tests/test_inspect.py`](../cli/tests/test_inspect.py) | Tests file-size reports, ignore behavior, and JSON output. |
| [`cli/tests/test_io.py`](../cli/tests/test_io.py) | Tests atomic writes, stale-file cleanup, filename sanitization, and transcripts. |
| [`cli/tests/test_learn.py`](../cli/tests/test_learn.py) | Checks convention discovery and saving through the legacy learn command. |
| [`cli/tests/test_main_coverage.py`](../cli/tests/test_main_coverage.py) | Exercises top-level CLI dispatch, diagnostics, and crash handling. |
| [`cli/tests/test_memory.py`](../cli/tests/test_memory.py) | Tests rules, categories, deduplication, and memory persistence. |
| [`cli/tests/test_pack.py`](../cli/tests/test_pack.py) | Tests pack arguments, profiles, permission errors, output formats, and token limits. |
| [`cli/tests/test_pack_benchmark.py`](../cli/tests/test_pack_benchmark.py) | Compares file-level and focused packing on committed Python and TypeScript fixes at equal budgets. |
| [`cli/tests/test_packer_engine_edge_cases.py`](../cli/tests/test_packer_engine_edge_cases.py) | Covers task-aware and empty-directory packing. |
| [`cli/tests/test_packer_engine_edge_cases_2.py`](../cli/tests/test_packer_engine_edge_cases_2.py) | Tests large inputs, file-size changes, decoding, and task ranking. |
| [`cli/tests/test_packer_streaming.py`](../cli/tests/test_packer_streaming.py) | Checks bounded inputs, budget exclusions, filename collisions, and temporary files. |
| [`cli/tests/test_powerhouse_commands.py`](../cli/tests/test_powerhouse_commands.py) | Exercises the five public commands and their options. |
| [`cli/tests/test_python_parser_exhaustive.py`](../cli/tests/test_python_parser_exhaustive.py) | Checks Python syntax extraction, name resolution, and parser errors. |
| [`cli/tests/test_qa_coverage.py`](../cli/tests/test_qa_coverage.py) | Covers parser size limits and pack read and budget failures. |
| [`cli/tests/test_qa_coverage_builder.py`](../cli/tests/test_qa_coverage_builder.py) | Exercises graph builder worker and sequential fallback branches. |
| [`cli/tests/test_qa_coverage_memory.py`](../cli/tests/test_qa_coverage_memory.py) | Covers invalid memory data and filesystem errors. |
| [`cli/tests/test_qa_coverage_utils.py`](../cli/tests/test_qa_coverage_utils.py) | Covers atomic-write failure cleanup and configuration validation. |
| [`cli/tests/test_qa_remediation_part2.py`](../cli/tests/test_qa_remediation_part2.py) | Covers pack settings, depth limits, manifest errors, process-worker behavior, and sensitive exclusions. |
| [`cli/tests/test_qa_remediation_part4.py`](../cli/tests/test_qa_remediation_part4.py) | Checks parser limits, worker timeouts, and analyzer timestamp and filesystem behavior. |
| [`cli/tests/test_qa_remediation_part5.py`](../cli/tests/test_qa_remediation_part5.py) | Checks manifest discovery, UTF-16 detection, binary exclusion, and token estimates. |
| [`cli/tests/test_qa_remediation_part6.py`](../cli/tests/test_qa_remediation_part6.py) | Checks crash logging, Git worktrees, pack collisions, CI worker counts, and parser limits. |
| [`cli/tests/test_ranking.py`](../cli/tests/test_ranking.py) | Tests baseline pack file ranking. |
| [`cli/tests/test_ranking_edge_cases.py`](../cli/tests/test_ranking_edge_cases.py) | Exercises tie and edge cases in task-aware ranking. |
| [`cli/tests/test_release_regressions.py`](../cli/tests/test_release_regressions.py) | Verifies offline packing, full-document budgets, CI clipboard suppression, target-aware JSON, initialization, and impact limits. |
| [`cli/tests/test_relevance.py`](../cli/tests/test_relevance.py) | Checks lexical term weights and graph relevance propagation. |
| [`cli/tests/test_scanner_architecture.py`](../cli/tests/test_scanner_architecture.py) | Tests architecture rule evidence and fallback behavior. |
| [`cli/tests/test_scanner_base.py`](../cli/tests/test_scanner_base.py) | Checks the scanner contract and scan errors. |
| [`cli/tests/test_scanner_dependencies.py`](../cli/tests/test_scanner_dependencies.py) | Tests Python and npm manifests and dependency scan errors. |
| [`cli/tests/test_scanner_dependencies_exhaustive.py`](../cli/tests/test_scanner_dependencies_exhaustive.py) | Checks dependency names, manifests, recursive includes, and strict parse cases. |
| [`cli/tests/test_scanner_framework.py`](../cli/tests/test_scanner_framework.py) | Checks framework inference from dependency sets. |
| [`cli/tests/test_scanner_language.py`](../cli/tests/test_scanner_language.py) | Checks file extension counts and primary language detection. |
| [`cli/tests/test_scanner_patterns.py`](../cli/tests/test_scanner_patterns.py) | Checks inferred project conventions from files and dependencies. |
| [`cli/tests/test_security_limits.py`](../cli/tests/test_security_limits.py) | Checks defensive limits and repository input validation. |
| [`cli/tests/test_stats_cmd.py`](../cli/tests/test_stats_cmd.py) | Tests metric reports, JSON, and validation in the stats command. |
| [`cli/tests/test_summary_cmd.py`](../cli/tests/test_summary_cmd.py) | Tests repository summary output and graph validation failures. |
| [`cli/tests/test_typescript_parser_exhaustive.py`](../cli/tests/test_typescript_parser_exhaustive.py) | Checks TypeScript syntax, paths, parser fallbacks, and supported file variants. |

## Frontend application

| File | Responsibility |
| --- | --- |
| [`frontend/.gitignore`](../frontend/.gitignore) | Ignores frontend build, local editor, and legacy workspace files while keeping the shared UI utility. |
| [`frontend/.prettierignore`](../frontend/.prettierignore) | Lists generated or excluded files that Prettier skips. |
| [`frontend/.prettierrc`](../frontend/.prettierrc) | Sets formatting conventions for frontend source. |
| [`frontend/bunfig.toml`](../frontend/bunfig.toml) | Sets Bun-specific package and development configuration. |
| [`frontend/components.json`](../frontend/components.json) | Defines shadcn component locations, icons, and import aliases. |
| [`frontend/eslint.config.js`](../frontend/eslint.config.js) | Configures TypeScript, React Hooks, and Prettier lint rules. |
| [`frontend/index.html`](../frontend/index.html) | Static HTML shell and entry point for the Vite application. |
| [`frontend/package-lock.json`](../frontend/package-lock.json) | Locks the npm dependency tree. |
| [`frontend/package.json`](../frontend/package.json) | Declares frontend scripts, dependencies, and dependency overrides. |
| [`frontend/public/favicon.png`](../frontend/public/favicon.png) | Browser icon served at /favicon.png. |
| [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) | Tests landing-page, header, footer, and copy-button behavior. |
| [`frontend/src/components/app/AppShell.tsx`](../frontend/src/components/app/AppShell.tsx) | Provides a reusable application layout with sidebar navigation. |
| [`frontend/src/components/site/Logo.tsx`](../frontend/src/components/site/Logo.tsx) | Renders Contextly logo and brand text components. |
| [`frontend/src/components/site/SiteFooter.tsx`](../frontend/src/components/site/SiteFooter.tsx) | Renders the landing-page footer. |
| [`frontend/src/components/site/SiteHeader.tsx`](../frontend/src/components/site/SiteHeader.tsx) | Renders the landing-page navigation and PyPI link. |
| [`frontend/src/hooks/use-mobile.tsx`](../frontend/src/hooks/use-mobile.tsx) | Exposes a media-query-based mobile breakpoint to components. |
| [`frontend/src/lib/utils.ts`](../frontend/src/lib/utils.ts) | Combines class names and resolves conflicting Tailwind classes. |
| [`frontend/src/main.tsx`](../frontend/src/main.tsx) | Mounts the client router, toast provider, and top-level error boundary. |
| [`frontend/src/routeTree.gen.ts`](../frontend/src/routeTree.gen.ts) | Generated TanStack routes and route type declarations. |
| [`frontend/src/router.tsx`](../frontend/src/router.tsx) | Creates the router and its React Query client. |
| [`frontend/src/routes/README.md`](../frontend/src/routes/README.md) | Describes file-based routing conventions. |
| [`frontend/src/routes/__root.tsx`](../frontend/src/routes/__root.tsx) | Defines route metadata, styles, providers, and fallback screens. |
| [`frontend/src/routes/index.tsx`](../frontend/src/routes/index.tsx) | Renders the marketing landing page, installer control, command examples, and usage tabs. |
| [`frontend/src/styles.css`](../frontend/src/styles.css) | Defines Tailwind theme tokens, typography, and global styles. |
| [`frontend/tsconfig.json`](../frontend/tsconfig.json) | Configures TypeScript type checking, JSX, and path aliases. |
| [`frontend/vite.config.ts`](../frontend/vite.config.ts) | Configures Vite routing, React, Tailwind, and Vitest. |

## Frontend UI components

| File | Responsibility |
| --- | --- |
| [`frontend/src/components/ui/accordion.tsx`](../frontend/src/components/ui/accordion.tsx) | Expandable content sections. |
| [`frontend/src/components/ui/alert-dialog.tsx`](../frontend/src/components/ui/alert-dialog.tsx) | Modal confirmation and cancellation. |
| [`frontend/src/components/ui/alert.tsx`](../frontend/src/components/ui/alert.tsx) | Inline feedback and callouts. |
| [`frontend/src/components/ui/aspect-ratio.tsx`](../frontend/src/components/ui/aspect-ratio.tsx) | Fixed-ratio content wrapper. |
| [`frontend/src/components/ui/avatar.tsx`](../frontend/src/components/ui/avatar.tsx) | Profile image and fallback initials. |
| [`frontend/src/components/ui/badge.tsx`](../frontend/src/components/ui/badge.tsx) | Compact styled status or category labels. |
| [`frontend/src/components/ui/breadcrumb.tsx`](../frontend/src/components/ui/breadcrumb.tsx) | Hierarchical navigation links. |
| [`frontend/src/components/ui/button.tsx`](../frontend/src/components/ui/button.tsx) | Shared action styles and button variants. |
| [`frontend/src/components/ui/calendar.tsx`](../frontend/src/components/ui/calendar.tsx) | Date picker layout and day cells. |
| [`frontend/src/components/ui/card.tsx`](../frontend/src/components/ui/card.tsx) | Content panels with title, body, and footer slots. |
| [`frontend/src/components/ui/carousel.tsx`](../frontend/src/components/ui/carousel.tsx) | Embla slide navigation and controls. |
| [`frontend/src/components/ui/chart.tsx`](../frontend/src/components/ui/chart.tsx) | Recharts container, theme, tooltip, and legend components. |
| [`frontend/src/components/ui/checkbox.tsx`](../frontend/src/components/ui/checkbox.tsx) | Styled checkbox control. |
| [`frontend/src/components/ui/collapsible.tsx`](../frontend/src/components/ui/collapsible.tsx) | Open and close state for a content region. |
| [`frontend/src/components/ui/command.tsx`](../frontend/src/components/ui/command.tsx) | Searchable command menu and dialog. |
| [`frontend/src/components/ui/context-menu.tsx`](../frontend/src/components/ui/context-menu.tsx) | Pointer-triggered context menu. |
| [`frontend/src/components/ui/dialog.tsx`](../frontend/src/components/ui/dialog.tsx) | Modal overlay with focus management. |
| [`frontend/src/components/ui/drawer.tsx`](../frontend/src/components/ui/drawer.tsx) | Vaul drawer with structured header, body, and footer. |
| [`frontend/src/components/ui/dropdown-menu.tsx`](../frontend/src/components/ui/dropdown-menu.tsx) | Button-triggered menus, submenus, and selectable items. |
| [`frontend/src/components/ui/form.tsx`](../frontend/src/components/ui/form.tsx) | React Hook Form field context, labels, and errors. |
| [`frontend/src/components/ui/hover-card.tsx`](../frontend/src/components/ui/hover-card.tsx) | Hover-triggered preview panel. |
| [`frontend/src/components/ui/input-otp.tsx`](../frontend/src/components/ui/input-otp.tsx) | Segmented verification-code entry. |
| [`frontend/src/components/ui/input.tsx`](../frontend/src/components/ui/input.tsx) | Styled text input. |
| [`frontend/src/components/ui/label.tsx`](../frontend/src/components/ui/label.tsx) | Accessible form label. |
| [`frontend/src/components/ui/menubar.tsx`](../frontend/src/components/ui/menubar.tsx) | Application menu bar and menu items. |
| [`frontend/src/components/ui/navigation-menu.tsx`](../frontend/src/components/ui/navigation-menu.tsx) | Navigation triggers, content panels, and indicator. |
| [`frontend/src/components/ui/pagination.tsx`](../frontend/src/components/ui/pagination.tsx) | Page links, arrow controls, and ellipsis. |
| [`frontend/src/components/ui/popover.tsx`](../frontend/src/components/ui/popover.tsx) | Anchored floating panel. |
| [`frontend/src/components/ui/progress.tsx`](../frontend/src/components/ui/progress.tsx) | Progress indicator and track. |
| [`frontend/src/components/ui/radio-group.tsx`](../frontend/src/components/ui/radio-group.tsx) | Mutually exclusive options. |
| [`frontend/src/components/ui/resizable.tsx`](../frontend/src/components/ui/resizable.tsx) | Drag handles and resizable panels. |
| [`frontend/src/components/ui/scroll-area.tsx`](../frontend/src/components/ui/scroll-area.tsx) | Scrollable viewport and styled scrollbars. |
| [`frontend/src/components/ui/select.tsx`](../frontend/src/components/ui/select.tsx) | Choice list with styled trigger and options. |
| [`frontend/src/components/ui/separator.tsx`](../frontend/src/components/ui/separator.tsx) | Horizontal or vertical divider. |
| [`frontend/src/components/ui/sheet.tsx`](../frontend/src/components/ui/sheet.tsx) | Edge-aligned modal panel. |
| [`frontend/src/components/ui/sidebar.tsx`](../frontend/src/components/ui/sidebar.tsx) | Responsive sidebar state, navigation, and collapse controls. |
| [`frontend/src/components/ui/skeleton.tsx`](../frontend/src/components/ui/skeleton.tsx) | Loading placeholder. |
| [`frontend/src/components/ui/slider.tsx`](../frontend/src/components/ui/slider.tsx) | Numeric slider control. |
| [`frontend/src/components/ui/sonner.tsx`](../frontend/src/components/ui/sonner.tsx) | Theme-aware toast provider wrapper. |
| [`frontend/src/components/ui/switch.tsx`](../frontend/src/components/ui/switch.tsx) | On and off toggle. |
| [`frontend/src/components/ui/table.tsx`](../frontend/src/components/ui/table.tsx) | Shared table structure and styling. |
| [`frontend/src/components/ui/tabs.tsx`](../frontend/src/components/ui/tabs.tsx) | Tabbed content navigation. |
| [`frontend/src/components/ui/textarea.tsx`](../frontend/src/components/ui/textarea.tsx) | Styled multiline input. |
| [`frontend/src/components/ui/toggle-group.tsx`](../frontend/src/components/ui/toggle-group.tsx) | Grouped toggle controls. |
| [`frontend/src/components/ui/toggle.tsx`](../frontend/src/components/ui/toggle.tsx) | Single pressed-state control. |
| [`frontend/src/components/ui/tooltip.tsx`](../frontend/src/components/ui/tooltip.tsx) | Accessible hover and focus hints. |
