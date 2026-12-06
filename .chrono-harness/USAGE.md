# 书库维护工具入口

组件的用途、开发仓库和示例见 [Chrono Harness 用户与开发者入口](https://github.com/chrono-harness/chrono-harness-main)。

开发分支为 `main`，正式分支为 `main`。本仓选装 `cache`、`ci`、`diagnostics`、`distribution`、`harness`、`host-bootstrap`、`host-release`、`inputs`、`instructions`、`judge-ci`、`judge-cost`、`judge-filemap`、`judge-mixed`、`judge-projects`、`registration`、`judge-routes`、`judge-workflow`、`pr`、`test-git`、`worktree`、`verus`。

[组织协作规范](https://github.com/chrono-harness/chrono-harness-instructions/blob/dev/docs/contributing.md)

首次检出运行 `mise trust` 和 `mise run harness-setup`。本仓默认安装策略为 `stable`，每次安装选择各工具最新正式版。固定配方读取 [.config/mise/conf.d/chrono-harness.toml](../.config/mise/conf.d/chrono-harness.toml)。模板答案 `tool_versions` 可以为每个工具选择 stable、preview 或精确标签。临时运行 `CHRONO_TOOL_CHANNEL=preview mise run harness-setup` 会为已选组织工具安装各自最新测试版，也可以把 `preview` 换成 `stable` 或精确的 `v` 标签。再次运行普通安装即可恢复本仓选择。CI 使用固定提交的组件安装 Action，校验 Linux 和 macOS 的二进制文件并核对宿主绑定。各分支、标签和 detached HEAD 使用相同规则。

刷新根指南使用 `mise run harness-setup`。`.chrono-harness/rules.json` 可用 `all` 配合 `exclude`，或 `only` 配合 `include` 逐项选择规则 ID，`off` 关闭继承。

用 `mise exec -- chrono-pr pr-reminders` 查看本地提醒，再运行 `mise exec -- chrono-pr pr-status --pr NUMBER --head-sha SHA` 查询 GitHub。

首次设置读取当前检出的 `origin` 和默认分支。书库模板使用 Copier 9.19.1 从 [官方源](https://github.com/chrono-harness/chrono-harness-copier/tree/9ddce56f99b8fad7182ea9de779f69a10433c957) 更新共用文件。本模板选用简体中文，采用的标签和宿主选项存于 `.chrono-harness/template-answers.yml`。书库下游使用 `./tbook template update` 接收托管清单。[模板升级说明](../docs/UPGRADING.md)

Linux 与 macOS 的配置按操作登记已核实的工具、运行时和未决输入。 macOS 的证明操作使用本次 Xcode 选择的 clang、ld 和 SDK。维护者可用 `DEVELOPER_DIR` 选择同一工具链的另一个安装目录。平台配置登记 SDK 名称、成员、链接与文件摘要，运行快照记录实际解析位置。

## 书库开发环境

在书库根目录运行 `mise -E books install python node`，再通过 `mise -E books exec -- ./tbook doctor` 检查当前环境。mise 从开发环境配置选择 Python 3.12.x 和 Node 22.x，并沿用各自的安装目录。要用另一个支持的 Python，例如 3.13，可运行 `mise -E books exec python@3.13 -- ./tbook template list --json`。已有项目虚拟环境时，`./tbook` 优先使用 `.venv/bin/python`，也可通过 `TBOOK_PYTHON` 明确选择解释器。

## 从改动到下游采用

在书库工作区运行 `mise run harness-check --list` 可查看变更路径、FILEMAP 依赖和选中的测试。默认范围从 `origin/main` 分支点到工作区，包含未提交文件，可用 `--base <ref>` 指定基线。运行 `mise run harness-check` 可按所选范围执行书库测试，以及模板仓的托管清单和 setup 脚本投影检查。

在已登记来源的固定提交上，普通书稿的原生检查运行 `.chrono-harness/bin/chrono-harness check --unit book`。两个平台均直接运行书库登记的 Python 入口。需要按全部登记输入检查本机时，运行 `.chrono-harness/bin/chrono-harness check`。CI 使用同一入口，通过 `--unit setup`、`--unit book` 或 `--unit publication` 执行所选单元。对应的 `.chrono-harness/state/<单元>/check.json` 记录实际基线、候选提交、判官状态和测试结果。平台配置按操作系统与架构选择，检查会核对登记的工具版本和所需输入。普通 macOS 书库操作沿用 `./tbook` 选择的 Python（至少 3.11），并在标准错误中报告实际版本与路径。原生证明的精确重放按其工具登记验证解释器与运行库。[平台配置](config.json)

CI 在 PR 合并候选和实际默认分支的 push 上运行 Linux 安装、宿主绑定和 FILEMAP 检查。首次安装、安装输入变化和手动恢复会额外验证 macOS arm64；模板发布标签复用同一提交的默认分支安装结果。Linux 原生文件检查在启动出版运行时前，核对 PR 合并树的两个父提交、工作区、已安装的 CI 工作流和已登记的必需检查。核对通过后，同一合并提交的必需 `Check` 选择并执行 Python 单元测试、浏览器回归、可视化套件和模板层清单校验。文件检查的其他登记操作照常执行。推送、手动文件检查、本地运行、macOS 验证及无法确认归属的 PR 由原入口执行所选测试。

书库作者从最新的 `origin/main` 建立贡献分支并开 PR。GitHub 的文件检查从分支创建记录取得首次发布的提交、时间与当时的目标分支，再核对 PR 合并提交的两个父提交。目标分支接收改动后，判官使用相应 PR 已成功的运行和实际 push 范围核对落地。来源缺失、发生歧义或超过宿主时效时，检测器或工作流判官会报告对应证据。可在 `Template file checks` 运行中查看各单元和汇总结果。

主线推送与手动给定两个提交时，模板的文件检查把已选可视化和工具浏览器测试发给 GitHub Actions 分片。作业 `check` 核对原生收集结果及本次分片报告。工作流把原始测试报告保留一天。手动运行填写完整的 `base` 和 `candidate`；无父提交的首次盘点用 `initial=true`、空基线。首次盘点、建分支及旧候选沿用该检出的原生检查。

模板发布 `.chrono-harness/FILEMAP.json`。下游可在同目录的 `filemap.project.json` 登记自有文件，或按团队分成多个 `filemap.*.json`。登记判官按每个端点读取这些文件。运行 `mise run harness-check --list` 查看漏登、失效路径和所选检查。[迁移与示例](../docs/UPGRADING.md#下游文件登记)

The template ships the root FILEMAP. Keep your own rows in sibling files named `filemap.*.json`, such as `.chrono-harness/filemap.project.json`. The registration judge reads them at each endpoint. Run `mise run harness-check --list` to see the selected checks.

开 PR 用 `mise exec -- chrono-pr pr-open`，按上节的 `pr-status` 核对候选提交。合入并部署后运行 `mise run harness-accept --pr <编号>`，核对该 PR 的落地提交、宿主安装与 Pages 的具体成功作业和步骤。模板发版使用现有 tag 工作流；在下游升级 PR 合入后，加上 `--release vX.Y.Z` 比较该提交安装的模板清单与上游 tag，按 Release 缓存清单核验附件摘要。命令向 stdout 写入证据链接，缺少对应运行、版本不一致或原始检查失败时以非零状态退出。

Pages 队列会合并等待中的发布。若该提交的运行已取消或完成但跳过部署，先用 `git fetch origin main` 取得完整历史，再在同一验收命令加 `--pages-sha <实际部署的完整 SHA>`。该提交须来自本分支的成功 push 部署、包含 PR 落地提交，并保留本次 PR 修改的文件。指定发行版时同时核对模板版本、清单和附件。输出分别记录原运行与覆盖它的部署。
