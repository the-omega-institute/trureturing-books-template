# 书库维护工具入口

组件的用途、开发仓库和示例见 [Chrono Harness 用户与开发者入口](https://github.com/chrono-harness/chrono-harness-main)。

开发分支为 `main`，正式分支为 `main`。本仓选装 `cache`、`ci`、`diagnostics`、`distribution`、`harness`、`host-bootstrap`、`host-release`、`inputs`、`instructions`、`judge-ci`、`judge-cost`、`judge-filemap`、`judge-mixed`、`judge-projects`、`registration`、`judge-routes`、`judge-workflow`、`pr`、`test-git`、`worktree`、`verus`。

[组织协作规范](https://github.com/chrono-harness/chrono-harness-instructions/blob/dev/docs/contributing.md)

首次检出运行 `mise trust` 和 `mise run harness-setup`。本仓默认安装策略为 `stable`，每次安装选择各工具最新正式版。固定配方读取 [.config/mise/conf.d/chrono-harness.toml](../.config/mise/conf.d/chrono-harness.toml)。模板答案 `tool_versions` 可以为每个工具选择 stable、preview 或精确标签。临时运行 `CHRONO_TOOL_CHANNEL=preview mise run harness-setup` 会为已选组织工具安装各自最新测试版，也可以把 `preview` 换成 `stable` 或精确的 `v` 标签。再次运行普通安装即可恢复本仓选择。CI 使用固定提交的组件安装 Action，校验 Linux 和 macOS 的二进制文件并核对宿主绑定。各分支、标签和 detached HEAD 使用相同规则。

刷新根指南使用 `mise run harness-setup`。`.chrono-harness/rules.json` 可用 `all` 配合 `exclude`，或 `only` 配合 `include` 逐项选择规则 ID，`off` 关闭继承。

用 `mise exec -- chrono-pr pr-reminders` 查看本地提醒，再运行 `mise exec -- chrono-pr pr-status --pr NUMBER --head-sha SHA` 查询 GitHub。

首次设置读取当前检出的 `origin` 和默认分支。书库模板使用 Copier 9.19.1 从 [官方源](https://github.com/chrono-harness/chrono-harness-copier/tree/9ddce56f99b8fad7182ea9de779f69a10433c957) 更新共用文件。本模板选用简体中文，采用的标签和宿主选项存于 `.chrono-harness/template-answers.yml`。书库下游使用 `./tbook template update` 接收托管清单。[模板升级说明](../docs/UPGRADING.md)

Linux 与 macOS 的配置按操作登记已核实的工具、运行时和未决输入。

## 从改动到下游采用

在书库工作区运行 `mise run harness-check --list` 可查看变更路径、FILEMAP 依赖和选中的测试。默认范围从 `origin/main` 分支点到工作区，包含未提交文件，可用 `--base <ref>` 指定基线。运行 `mise run harness-check` 可按所选范围执行书库测试，以及模板仓的托管清单和 setup 脚本投影检查。

在已登记来源的固定提交上，用 `.chrono-harness/bin/chrono-harness check` 运行原生判官。CI 使用同一入口，通过 `--unit setup`、`--unit book` 或 `--unit publication` 执行所选单元。对应的 `.chrono-harness/state/<单元>/check.json` 记录实际基线、候选提交、判官状态和测试结果。平台配置按操作系统与架构选择，检查会核对登记的工具版本和所需输入。例如 macOS arm64 配置登记了 Git、Python 和系统 shell 的版本；本机版本不同时，请按命令的诊断核对环境，在报告中注明实际执行的检查。[平台配置](config.json)

CI 在 PR 合并候选和实际默认分支的 push 上运行 Linux 安装、宿主绑定和 FILEMAP 检查。首次安装、安装输入变化和手动恢复会额外验证 macOS arm64；模板发布标签复用同一提交的默认分支安装结果。书籍测试由原有 CI 矩阵执行。原生文件检查在干净的 PR 合并树上核对两个父提交、已安装的 CI 工作流和已登记的必需检查；符合时，工具浏览器和可视化套件的执行结果见该 PR 的必需 `Check`，原生作业继续执行所选单元测试。自定义工作流、其他事件和本地检查执行各自的完整选测。

书库作者从最新的 `origin/main` 建立贡献分支并开 PR。GitHub 的文件检查从分支创建记录取得首次发布的提交、时间与当时的目标分支，再核对 PR 合并提交的两个父提交。目标分支接收改动后，判官使用相应 PR 已成功的运行和实际 push 范围核对落地。来源缺失、发生歧义或超过宿主时效时，检测器或工作流判官会报告对应证据。可在 `Template file checks` 运行中查看各单元和汇总结果。

模板发布 `.chrono-harness/FILEMAP.json`。下游可在同目录的 `filemap.project.json` 登记自有文件，或按团队分成多个 `filemap.*.json`。登记判官按每个端点读取这些文件。运行 `mise run harness-check --list` 查看漏登、失效路径和所选检查。[迁移与示例](../docs/UPGRADING.md#下游文件登记)

The template ships the root FILEMAP. Keep your own rows in sibling files named `filemap.*.json`, such as `.chrono-harness/filemap.project.json`. The registration judge reads them at each endpoint. Run `mise run harness-check --list` to see the selected checks.

开 PR 用 `mise exec -- chrono-pr pr-open`，按上节的 `pr-status` 核对候选提交。合入并部署后运行 `mise run harness-accept --pr <编号>`，核对该 PR 的落地提交、宿主安装与 Pages 的具体成功作业和步骤。模板发版使用现有 tag 工作流；在下游升级 PR 合入后，加上 `--release vX.Y.Z` 比较该提交安装的模板清单与上游 tag，按 Release 缓存清单核验附件摘要。命令向 stdout 写入证据链接，缺少对应运行、版本不一致或原始检查失败时以非零状态退出。

Pages 队列会合并等待中的发布。若该提交的运行已取消或完成但跳过部署，先用 `git fetch origin main` 取得完整历史，再在同一验收命令加 `--pages-sha <实际部署的完整 SHA>`。该提交须来自本分支的成功 push 部署、包含 PR 落地提交，并保留本次 PR 修改的文件。指定发行版时同时核对模板版本、清单和附件。输出分别记录原运行与覆盖它的部署。

Pages 运行重复执行时，默认验收最新一次。在同一命令加 `--pages-attempt 1` 可核验第一次部署，其他次数用相应的正整数。与 `--pages-sha` 合用时，次数属于该 SHA 的部署运行。验收核对该次 push、Deploy 作业及其中成功执行的部署步骤，并输出带尝试编号的运行链接。
