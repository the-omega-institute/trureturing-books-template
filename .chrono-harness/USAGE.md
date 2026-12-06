# Workspace tool guide

Find tools and source repositories in the [Chrono Harness project index](https://github.com/chrono-harness/chrono-harness-main).

On first checkout, run `mise trust` and `mise run harness-setup`. Setup binds the checkout to its Git remote and default branch, installs the selected tools and refreshes the root guide. The default tool channel is `stable`. Set per-tool channels or exact tags under `tool_versions` in the Copier answers. For a one-off selection, set `CHRONO_TOOL_CHANNEL` to `stable`, `preview` or an exact tag. CI verifies installed tools on the configured Linux and macOS platforms. [Pinned recipes](../.config/mise/conf.d/chrono-harness.toml)

The workspace uses English for the shared guide and collaboration templates. The Copier version, language and selected tools are recorded in `.chrono-harness/template-answers.yml`. Books automatically adopts stable Copier releases. Downstream repositories adopt the Books release through `./tbook template update`. [Copier source](https://github.com/chrono-harness/chrono-harness-copier/tree/0b5037f2cf8ee42df59c5b2ea3994b7a18ebfaac) · [Upgrade guide](../docs/UPGRADING.md)

Select shared rules in `.chrono-harness/rules.json` with `all`, `only` or `off`. Use `exclude` with `all` and `include` with `only`. Refresh the guide with `mise run harness-setup`.

Use `mise -E books exec python node -- ./tbook doctor` to check the book toolchain with Python 3.12 and Node 22. `./tbook` also accepts `TBOOK_PYTHON` and uses the project’s `.venv/bin/python` when available.

## Check changed files

Run `mise run harness-check --list` to see changed paths, FILEMAP dependencies and selected checks. The default baseline is the branch point with `origin/main`, and the selection includes working changes. Use `--base <ref>` to select another baseline. Run `mise run harness-check` for the selected operations.

For a fixed commit with registered provenance, `.chrono-harness/bin/chrono-harness check --unit book` runs the publication check. The same entry point selects `setup` and `publication` for their operations. Read the original reports in `.chrono-harness/state/<unit>/check.json`. The proof checks verify the registered compiler and record the selected Python runtime. On macOS, `DEVELOPER_DIR` selects the Xcode installation. [Platform configuration](config.json)

Keep repository-owned registration rows in `filemap.project.json` or another `filemap.*.json` in this directory. The registration judge reads each Git endpoint. On pushes and manual checks, Actions runs selected browser work in parallel and the `check` job validates each assigned result. For manual checks, provide full `base` and `candidate` commits. A parentless inventory uses `initial=true` and an empty base. [Registration examples](../docs/UPGRADING.md#下游文件登记)

## Pull requests and deployment

Run `mise exec -- chrono-pr pr-reminders` for local reminders and `mise exec -- chrono-pr pr-status --pr NUMBER --head-sha SHA` to check a specific candidate. Use `mise exec -- chrono-pr pr-open` to open the pull request. [Contribution guidelines](../CONTRIBUTING.md)

After merge and deployment, run `mise run harness-accept --pr NUMBER` to check the landed commit, installation and Pages jobs. A successful later deployment can cover the candidate when the Pages queue coalesces runs. Use `--pages-sha <full SHA>` to record that deployment. After a downstream template upgrade, use `--release vX.Y.Z` to compare the installed manifest and published assets. The command writes evidence links and exits nonzero when a required check fails or evidence is missing.
