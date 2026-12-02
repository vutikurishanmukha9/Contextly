# Contextly 1.1.2 audit and release

The audit started from commit `a8b8bc6` and covered the Python CLI, the Vite frontend, package metadata, and CI. The [codebase map](codebase-map.md) describes every repository file in scope.

## Findings addressed

| Priority | Finding | Repair |
| --- | --- | --- |
| High | A fresh offline install could fail before packing because the tokenizer fetched its vocabulary. | Use a verified local tokenizer cache when available and report a local estimate otherwise. |
| High | A limited pack could exceed its budget because the excluded-file list and Markdown framing were added after selection. | Measure written content, reject limits below the pack header, and include an exclusion list only when it fits. |
| High | Failed pack attempts could leave empty destination files. Cleanup could remove a concurrent writer's temporary file. | Stage output first, reserve a unique destination, preserve current writes, and clean up failed output. |
| High | Graph and pack input paths could refer to files outside the project or bypass exclusions through alternate filesystem paths. | Validate resolved source, manifest, and parser configuration paths during graph parsing, packing, inspection, and context generation. |
| High | Fused exports could leave embedded delimiters intact, and the legacy export writer could leave partial output. | Escape tags in both inputs through one formatter and publish exports atomically. |
| High | Advisory scans flagged the CLI's file-locking dependency, Python 3.9 tokenizer dependencies, and frontend packages including unused server tooling. | Replace the vulnerable locking dependency, use local token estimates on fresh Python 3.9 installs, and update or remove affected frontend packages. Audit each supported Python version at release time. |
| Medium | Analysis progress, scanner warnings, and task-packing messages could pollute JSON or shell stdout. CI clipboard behavior also depended on the test runner environment. | Reserve stdout for the requested payload, send warnings to stderr, and share the clipboard policy across entry points. |
| Medium | Analysis modes could ignore the selected target and the legacy stats command ignored its own exclusion flag. | Honor diagnostic targets and apply stats exclusions. Summary also emits JSON and counts only import edges for hubs. |
| Medium | The impact cap could stop before reporting any dependencies found at a highly connected node. Relative dependents could lose their domain or path. | Bound discovery, process all queued dependents, and retain repository-relative paths in reports. |
| Medium | Parallel graph fallback could preserve partial results and errors from previous runs. Ambiguous dotted symbols could resolve by worker order. | Clear partial state before retry, emit stable graph ordering, and keep ambiguous suffixes unresolved. |
| Medium | Initialization inferred frameworks from arbitrary text in a root manifest and could generate profiles pointing to missing folders. | Detect frameworks from parsed dependencies in monorepo manifests and build profiles from existing directories. |
| Medium | Falsy non-mapping YAML could be treated as an empty memory vault, and simultaneous first use could race. | Reject invalid YAML values before saving and lock initial creation. |
| Medium | Deep Windows paths could break atomic writes and export result creation. | Use extended Windows paths for I/O and compact transcript paths when needed. |
| Medium | The frontend's shared styling helper was excluded by Git, standalone type checking failed, and forked Vitest workers timed out on Windows. | Track the helper, use Vitest's configuration type, run test workers as threads, and gate frontend CI on a TypeScript check. |
| Medium | Package metadata advertised Python versions without supported parser wheels. The distributions omitted the EULA, and the source archive omitted test fixtures. | Declare Python 3.9–3.12, ship the EULA in both archives, and include the changelog and test fixtures in the source archive. |
| High | TypeScript analysis sliced text using byte offsets and could resolve imports against another package's config. | Decode AST ranges from the UTF-8 source, read the nearest config and local extensions, and track re-exports and literal dynamic imports. [TypeScript module resolution](https://www.typescriptlang.org/docs/handbook/modules/reference.html#paths) |
| High | Nested ignore files and explicit target scoping could give different file sets across analysis and packing. | Apply directory-scoped ignore rules throughout source collection and preserve repository-relative paths in analysis. [Git ignore rules](https://git-scm.com/docs/gitignore) |
| Medium | The generated project context omitted graph-derived entry points and hubs. Pack output for scripts required a shell assignment. | Include graph findings and analysis scope in both generator formats. Add `pack --stdout` for the full prompt. |
| Medium | Grouping a pack by domain could admit lower-ranked files before higher-ranked files. | Admit bounded and task-focused pack contents in file rank order across domains. |
| Medium | Deleting a memory rule or clearing the vault could overwrite a concurrent update. | Keep reads and writes inside one vault lock for each operation and reject conflicting action flags. |

## Remaining work

| Issue | Remediation |
| --- | --- |
| Python 3.13 and newer require a parser package with supported wheels. | Migrate from `tree-sitter-languages` to maintained language-specific grammars and expand the installation matrix. [Published parser wheels](https://pypi.org/project/tree-sitter-languages/1.10.2/#files) |
| Token counts without a local vocabulary are estimates. Python 3.9 uses estimates by default. | Evaluate bundling a redistributable tokenizer vocabulary. Focused mode now budgets the complete prompt and offers a strict counting option. |
| Module-level static imports and re-exports resolve to definitions. Dynamic dispatch, local imports, and package-based TypeScript configuration can remain unresolved. | Expand scope-aware symbol resolution and add language-service integration where it improves measured graph accuracy. |
| The canonical analysis bundle is atomic. Applications that consume the two legacy paths independently can observe different generations after a write failure. | For coherent reads, use `.contextly/analysis.json`, which contains the knowledge, rendered context, and generation ID. |
| Very large forced packs can require substantial memory for exact tokenization and prompt fusion. | Extend the [context benchmark](context-quality.md) with production-scale workloads and design a bounded fusion path. |

## Release workflow

Package version `1.1.2`, its changelog entry, and the dependency lock are in the workspace. PyPI lists `1.1.1` as the current public version. The repository and PyPI declare the Contextly proprietary EULA. A change to open-source licensing needs a maintainer decision about license terms. [Contextly on PyPI](https://pypi.org/project/contextly/)

1. Merge the reviewed patch after the CLI and frontend CI checks pass.
2. Replace `Unreleased` in the changelog with the release date. Publish a GitHub release from that commit with tag `v1.1.2`.
3. The release workflow tests the CLI, audits dependencies, checks that the tag equals the package version, validates both distributions with Twine, and smoke-tests the installed wheel.
4. The workflow transfers the verified artifacts to the `pypi` environment and publishes through the configured Trusted Publisher. Confirm both files on PyPI and smoke-test `pip install contextly==1.1.2`. [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/)

## Local verification

| Check | Result |
| --- | --- |
| CLI suite on Windows with Python 3.9–3.12 | 425 passed and one Unix-only test skipped on each version. Line coverage ranged from 95.30% to 95.45%, above the 95% CI minimum. |
| Installed CLI smoke tests on Windows | Git-focused packing, impact source chains, and cross-command cache reuse passed on Python 3.9 and 3.12. The Python 3.12 full-prompt count matched an independent count from the local `cl100k_base` tokenizer. |
| Python package artifacts | The wheel and source archive passed strict Twine checks. Both contain the EULA. |
| Python dependency audit | No known vulnerabilities reported for the resolved Python 3.9 and 3.12 runtime dependency sets. |
| Frontend clean checkout | Dependency audit reported zero vulnerabilities. Lint, type checking, production build, and all 3 tests passed. |

The GitHub Actions release workflow runs after a maintainer publishes the GitHub release.
