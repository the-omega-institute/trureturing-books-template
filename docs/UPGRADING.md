# 模板升级 · Upgrading the template

1.0.0 改为源文件入库；升级时取消跟踪派生图片并保留工作区副本，自有生成器与旧分支的迁移见 [源文件与派生产物](SOURCE-ONLY.md)。


本书库基于 [trureturing-books-template](https://github.com/the-omega-institute/trureturing-books-template)。模板以语义化版本发布（tag `vX.Y.Z`），下游书库通过 `./tbook template update` 升级。

## 1. 托管与自有

`template.toml` 定义了边界：

- **托管**（`[managed].paths`）：`tools/`、`theme/`、`templates/`、`skills/`、`docs/`、`.github/workflows/`、`.github/actions/`、`.claude/`、`CLAUDE.md`、`AGENTS.md`、`tbook`、`template.toml`、`template-manifest.json`、`requirements.txt`、`package.json`、`package-lock.json`、`.gitignore`、`.editorconfig`。升级时同步（新增、修改、删除）。
- **例外**（`[managed].exclude`）：`skills/local-*`（书库自己的 skill）、`docs/project/`（书库自己的文档）。
- **自有**：`books/`、`site.toml`、`trureturing.lock.json`、`i18n/`、`PROJECT.md`、`README.md`、`LICENSE`，以及任何不在托管路径下的文件。升级永不触碰。

`CONTRIBUTING.md`、`.github/ISSUE_TEMPLATE/` 与 `.github/pull_request_template.md` 同样由模板托管；下游额外的 Issue 表单使用 `.github/ISSUE_TEMPLATE/local-*`。升级会安装 PR 命名检查；分支保护与历史 PR 迁移变量需在各仓库分别设置，见 [贡献规范](../CONTRIBUTING.md)。

书库模板随托管清单分发 Chrono Harness 的安装脚本、mise 配方、规则、许可和 GitHub 工作流，来源为 [chrono-harness-copier](https://github.com/chrono-harness/chrono-harness-copier/releases)。新建或升级书库后，在根目录运行 `mise trust` 和 `mise run harness-setup`。安装会把当前仓库和默认分支写入 `.chrono-harness/template-answers.yml`，并在本地生成 `.chrono-harness/pr.json`。提交答案中的宿主身份，运行时生成的绑定、工具选版回执与提醒数据库只留在本地。以后升级若产生答案文件冲突，合入新组件选项并保留本书库的仓库名与分支，再运行 setup 核对绑定。[维护工具说明](../.chrono-harness/USAGE.md)

书库模板每日检查 Copier 源的 GitHub 正式发行。`.chrono-harness/template-answers.yml` 的 `_src_path` 和 `_commit` 记录采用的来源和标签。稳定依赖工作流用 Copier 9.19.1 读取本仓答案，在独立检出中三方合并，随升级 PR 更新答案和托管清单。遇到冲突、固定工具降级或超出托管范围的路径时，日志列出需要适配的输入。安装时 `mise run harness-setup` 为每个已选工具解析正式版，并用发行摘要校验下载。下游通过原有模板升级 PR 接收这些配置。

Dependabot 每天检查 GitHub Actions、根目录的 npm 和 Python 包、影片的 Python 包及工具链容器镜像。Playwright 的 npm 包与容器镜像在同一个 PR 升级，镜像自测对照实际浏览器版本。模板仓库的更新 PR 同步生成托管文件清单，自动合并遵循分支上的必需检查。定时任务沿用模板同步的 `BOT_TOKEN`。要让机器人能够更新工作流并自动触发后续 CI，令牌需要本仓库 Contents、Pull requests 和 Workflows 读写权限。

书库 CI 将上游组件安装 Action 固定到提交 SHA，Dependabot 每天检查这些引用并向本仓库提 PR。19 个组件提供 20 个命令，其中 test-git 也提供 test-git-profile。chrono-inputs 通过 mise 的正式版安装流程更新。

直接从发行页下载的依赖也按日检查。各组独立开 PR，涵盖 mdBook、Tectonic、Verus 及其指定的 Rust 编译器、Harness 固定下载与摘要、字体、Kokoro 模型、Nyx SDK 和随书分发的 Three.js。模板内的 `stable-dependencies.yml` 也支持手动运行。Chakra Petch 使用 Google Fonts 主分支发布的字体文件。每日任务只跟踪该字体目录的提交，并在同一个 PR 中更新下载地址和四个字重的 SHA-256。Lean 证据依赖由 `trureturing-bump` 按冻结声明和分支归属单独验证。

`template-manifest.json` 记录当前版本每个托管文件的 sha256 与权限位，用来判断“本地是否改过”。

### 下游文件登记

模板维护 `.chrono-harness/FILEMAP.json`。在同一目录创建 `filemap.project.json` 保存自己的登记。按需可使用多个 `filemap.*.json`。每个分片都包含 `files` 数组。每条路径在所有表中只登记一次，包括分片本身。

The template owns the root FILEMAP. Put project rows in one or more sibling `filemap.*.json` files. Each file contains a `files` array. Register each path exactly once, including the fragment itself.

例如，下游为自己的首页提交以下 `.chrono-harness/filemap.project.json`。中英文有独立源文件时，分别登记其路径。

```json
{
  "files": [
    {"path": ".chrono-harness/filemap.project.json", "owner": "maintenance", "surface": "judge-policy", "cost": "unmeasured", "edges": [], "verification": {"role": "data", "roots": []}},
    {"path": "pages/local/index.html", "owner": "publication", "surface": "product", "cost": "unmeasured", "edges": [{"kind": "runtime-input", "to": "file:site.toml"}, {"kind": "test-execution", "to": "test:tbook"}], "verification": {"role": "data", "roots": []}}
  ]
}
```

升级已有书库时，对照已安装模板的基线，把旧主表中下游新增的行移入同级分片，并恢复模板主表。逐条保留下游行的归属、依赖和测试。旧主表如含有对模板行的自定义修改，先按现有升级流程保留本地文件与 `.template-new`，协调该行的单一归属后再提交。运行 `mise run harness-check --list` 核对路径与选测；以后的模板升级只更新托管文件。

For an existing installation, compare the root to the installed template version and move project additions to the sibling file. Keep the local copy and the updater’s `.template-new` for conflicts on shared rows. Reconcile each row under one owner, then run `mise run harness-check --list`. Later template upgrades leave your project fragment in place.

升级改变哪些文件须显式登记时，先找出仍开放且增删、改名了这类文件的 PR。若它们已启用自动合并，先暂停，待复验通过后恢复。升级落地后，在下游 GitHub 分支保护中核对贡献规范列出的必需检查及来源应用。[仓库初始化与维护](../CONTRIBUTING.md#仓库初始化与维护)

对这些 PR，查看 `file-checks.yml`（原生文件检查）的运行记录。启用自动安装验收的仓库还应核对 `check.yml`（Harness setup）。确认实际检出的合并提交以包含升级的目标分支提交为第一父，以 PR 当前的 head 为第二父。若缺少检查或只查过旧树，将包含升级的目标分支合入该 PR 的源分支，触发常规 PR 检查。取得新树的成功结果后按原流程合并。

原生检查的历史基线漏登文件时，普通正文或工具变更仍报错。仅补登记的候选可以增加恰好覆盖所有漏登普通文件的行：固定 Git 两端的路径集合、模式、非 FILEMAP 文件对象、所有已有文件行和非文件登记均须保持不变，候选清单仍须完整。适配器保留原基线漏登清单，并通过原基线和候选的真实边为补登路径选测；不为历史基线虚构登记。补登修复须先提交，再按两个固定提交核对；缺少 Git 对象身份的工作树不获此恢复准入，普通有效基线的本地检查不变。此恢复不接受正文、工具、政策或不完整补登，原生判官的对应能力仍须通过正常发行和宿主升级接入。

书库可在自己的 `site.toml` 中设置 `[ci.source_admission]`。当独立项目由其他仓库负责时，设 `files_only_fragments = true`，各个 `filemap.*.json` 分片可保留文件登记及 Registration 判官核验的 `retirements`。文件可以照常依赖出版测试。启用此项时，根 FILEMAP 和项目登记须与安装的模板一致。设 `registered_visualizations = true` 可要求交互页面目录归属书中已登记的卡片。设 `cited_figures = true` 可要求绘图程序由目录列出的章节引用，绘图辅助模块从这些程序的导入关系核对。可用 `host_paths` 数组声明可接收的书库自有路径。模式从仓库根开始，每个 `*` 匹配一层目录中的名称，`**` 可跨目录匹配，例如 `books/*/en/**/*.md` 包含英文子章节。已列入上游模板清单且由模板管理的路径由模板交付。宿主需将自有的模板元数据、扩展分片和出版素材列入自己的范围。

本地运行 `./tbook test --list`，PR 由 `Check` 对固定合并树执行同一判定。删除的路径从候选树消失。增删限制或更新模板清单时会检查当时的全部路径，启用限制前应先迁移已有独立项目。

### 随书程序和验证操作

书库可以在同一个 `filemap.*.json` 分片登记复算程序、验证它的操作和负责运行该测试的单元。这份分片和书库自己的证明源码由书库维护。模板升级会保留它们。

1. 在 `files` 中为程序登记 `verification.role = "program"`。每个 `roots` 条目用 `path` 指向实际证明源码，用 `operation` 指向编译它的 Verus 操作。证明源码也要登记。把程序连接到相应的 `test-execution` 目标。编译操作沿用模板中 `verify.setup-source` 的严格 Verus 参数和输出契约，换成本书的源码及独立的输出路径。保留带 SHA-256 的 dep-info 输出，runner 用它核对程序是否确实参与了该次编译。参见[模板的项目与操作登记](../.chrono-harness/projects.json)。
2. 用 `scripts` 或 `projects` 登记程序与测试，以及实际运行的工具和参数。分片采用根项目登记的格式。程序和测试脚本分别用 `test_script` 和 `tests_for` 指向对方。在同一分片的 `project_edges` 中，用 `test-execution` 把程序连到它的测试。需要新所有者时在该片的 `owners` 中声明。
3. 在 `execution_plans` 中用测试 ID 登记有序的操作列表、超时和输出上限。用 `test_costs` 记录该测试的成本。用 `unit_tests` 将计划分给模板已有单元。例如，转子实验的分配为 `{"book": ["test:arc-rotor-readout"]}`。一个计划只分给一个单元。操作或计划与上游重名时，登记器会给出两个定义的位置。
4. 在定义该计划的同一分片加入 `test_input_closure`。用 `coverage.required` 列出测试读取的外部输入域，每个域在 `coverage.rows` 中登记一次。已核实的输入在 `bindings` 中引用平台已有的工具或环境节点，并在 `project_edges` 中连接到测试。源码、锁文件和测试数据使用 FILEMAP 文件边。未核实的输入填写 `state: "unresolved"`、空绑定和具体原因。两端的所有登记计划都需要覆盖记录；选中测试时，对应的未决输入会阻止执行。
5. 用 `mise run harness-check --list` 核对文件变更选中的测试。在提交上运行宿主的原生检查，核对编译器记录的输入、操作输出及单元报告。缺少程序分类时，调度器会报告该程序的具体路径。转子实验的证明读取卡片实际加载的 JavaScript，运行时逐行核对 16 行读数。把第一行的 3/13 改为 4/13 后，程序会报告读数与证明给出的结果不符。[书库用例及正反例](https://github.com/the-omega-institute/trureturing-books-template/issues/272#issuecomment-7379562924)


如果已经接入的计划缺少覆盖记录，先在当前版本支持的两个平台配置里登记该计划的输入，执行检查并把这项迁移合入默认分支。然后用 `./tbook template update` 安装支持 `test_input_closure` 的正式版，将相同的 bindings、required 和 rows 移至定义该计划的书库分片。若更新器生成 `.template-new`，核对迁出的声明后采用新版本的平台配置。这样基线与候选各有一份可供判官读取的记录。[书库的基线补登记](https://github.com/the-omega-institute/trureturing-books/pull/8266)

转子实验分片中的计划和分配如下。操作名分别对应前面登记的准备、编译证明、核对实际读数和 JavaScript 测试。

```json
{
  "project_edges": [
    {"from": "script:arc-rotor-card", "kind": "test-execution", "to": "test:arc-rotor-readout"}
  ],
  "execution_plans": {
    "test:arc-rotor-readout": {
      "operations": ["prepare.arc-rotor", "verify.arc-rotor", "exercise.arc-rotor", "test.arc-rotor-readout"],
      "timeout_seconds": 300,
      "output_limit_bytes": 2097152
    }
  },
  "test_costs": [{"test": "arc-rotor-readout", "cost": "unmeasured"}],
  "unit_tests": {"book": ["test:arc-rotor-readout"]}
}
```

A book can keep its proof sources, file classifications, project or script actions, execution plans, and CI unit assignments in its own files. A plan names the operations that verify the program and exercise its observable behavior. Connect each script to its paired test in the fragment’s `project_edges`, then assign the test to an existing unit using `unit_tests`. The registration judge evaluates each Git endpoint independently and reports both locations when declarations collide.

### 派生模板的自动安装验收与 Pages

从书库派生另一个 GitHub 模板时，可在下游自有的 `site.toml` 中指定自动任务的仓库。若来源审核先创建草稿 PR，再把 PR 编号绑定到最终提交，可将草稿阶段推迟到准备评审时。

```toml
[template]
defer_draft_pr_checks = true

[template.workflows]
harness_setup = "publisher/proof-template"
pages = "publisher/proof-template"
ci_schedule = "publisher/proof-template"
lean_verify = "publisher/proof-template"
trureturing_bump = "publisher/proof-template"
release_preview = "publisher/proof-template"
template_sync = "publisher/proof-template"
```

普通书库默认跳过自动 Harness 安装验收及其 macOS 作业。需要验收的单个书库可将 GitHub Actions 仓库变量 `CHRONO_TEMPLATE_SETUP_CI` 设为 `true`。上面的 `harness_setup` 选项让指定的派生模板从首次推送起执行验收，手动 PR 验收入口也可单独使用。

使用支持此选项的 `./tbook template update`，将选中的工作流与配置一并提交。省略一个键时，该工作流采用 Books 的默认范围。模板的 PR、发布和默认分支仍走原有验收；由它生成的仓库从首次推送起即跳过已限定范围的自动安装和 Pages 任务。后五项只限定定时任务，各仓可用手动入口维护，Release 仍可调用引用检查。Pages 的来源验证以及成功后的触发事件由实际发布者登记。原生文件检查自行准备工具。使用 `chrono-pr` 的派生仓须使自己的必需状态列表与实际运行的检查相符。模板更新发现双方都修改了同一工作流时，会保留本地文件并输出带所选仓库的 `.template-new`。

根模板和每一个模板层可在自己的 `[managed].draft_pr_workflows` 中登记属于自己的工作流路径。工作流订阅默认 `pull_request` 事件，在需要按草稿状态延迟的 job 条件中放置 `!(false && github.event.pull_request.draft)`。选用推迟时，更新器订阅 `ready_for_review`，并令这些 job 在草稿 PR 上跳过。已准备评审的 PR 后续更新仍会验证。启用该选项后，书库 CI 和文件检查为每次草稿事件分配独立的并发组，即使草稿事件延迟送达，也不会取消正在运行或排队的就绪检查。草稿的汇总检查使用单独的名称；就绪检查沿用仓库配置的名称。修改宿主选项后，使用同一正式版本的更新入口分别重新生成根模板和已选层的工作流。

## 2. 升级

```bash
./tbook template status              # 当前版本；本地改过、缺失、多出的托管文件
./tbook template update --dry-run    # 预览到最新版本的变化
./tbook template update              # 执行；--to vX.Y.Z 指定版本；--source <路径或 git URL> 指定来源
```

不带 `--to` 时目标是最新的正式发布（`vX.Y.Z`，不含预发布），而且**从不倒退**：最新发布比 `template.toml` 的版本旧（例如书库用 `--to` 升到了预发布），或版本号相同但托管文件来自另一个快照（例如在两次发布之间从模板 `main` 分支创建的书库），命令什么也不改，只在摘要中说明原因。确需降级或与该发布重新同步时，用 `--to` 明确指定版本。`--source` 是普通目录时，目标就是该目录：它是明确指定的，即使版本更旧也照常执行，只在摘要中警告这是降级。

每个托管文件按三方比较处理（基准是本地清单记录的旧版本）：

| 本地 | 上游 | 结果 |
| --- | --- | --- |
| 未改 | 改了 / 新增 / 删除 | 采用上游 |
| 改了 | 未改 | 保留本地 |
| 改了 | 改了 | **冲突**：保留本地，上游版本写入 `<file>.template-new` |

“本地删除”指书库曾经有过这个文件：清单列出、但本地不存在且 git 历史中从未出现过的文件（例如接入模板时复制来的清单所列的文件，见第 5 节）按“上游新增”安装。浅克隆或不是 git 仓库时无法判断，按清单处理。

git 历史指 `HEAD` 可达的全部提交，包括以合并提交（merge commit）并入的分支：在升级 PR 的分支上删掉不需要的新托管文件，再以合并提交合入，这个文件此后保持删除。Squash 合并不保留分支上的提交，这样删掉的文件从未进入 `main` 的历史，下次升级会重新安装它（`template-sync` 也会为此再开 PR）。要让它保持删除，用合并提交合入升级 PR，或者先原样合入，再在 `main` 上单独提交删除。

有冲突时命令以退出码 3 结束（`--dry-run` 预览时，若真正执行会冲突，同样返回 3）。逐个合并后删除 `.template-new` 文件。`--force` 直接采用上游（会丢弃本地改动，慎用）。`--source` 接受 git URL、本地 git 仓库或普通目录（此时不能用 `--to`）。`--to` 接受版本号、tag、分支或提交 SHA；来源是 URL 时 SHA 须写完整的 40 位，本地 git 仓库也接受缩写。摘要语言默认是 `site.toml` 中 `languages` 的第一个，`TBOOK_LANG=zh|en` 可指定。

升级完成后会运行 `tools/migrations/` 中跨越版本的迁移脚本（取自新版本模板，各在一个新的 Python 进程中运行，见 `tools/migrations/README.md`），并把摘要写到 `build/template-update.md`。然后：

```bash
.venv/bin/pip install -r requirements.txt && npm ci
./tbook test --list
./tbook test
# 另对受影响书籍运行 check --book <slug>，并构建受影响格式。
```

若清单因模板、工具或共享运行时改动而覆盖大部分或全部浏览器套件，不要在本地串行执行；停止并交给 CI 的并行矩阵验证。完整本地测试只能在用户明确要求时运行。

### 跨 v1.36 升级时，registration 报旧基线缺少输入

v1.36 引入的原生检查会分别读取升级前后的配置。如果 registration 报 `E_EVIDENCE_UNRESOLVED`，先看错误指向哪个端点。以下步骤适用于 `base: endpoint requires enabled selected-tests coverage or a complete closure`，路径为 `/config/input_closure/coverage`。这表示默认分支在升级前没有登记检查所需的输入。保留失败运行和它标出的基线提交。

1. 从书库当前默认分支另开一个升级 PR，先安装上游预登记输入的完整提交。该提交在模板中标为 1.35.1，位于正式标签 `v1.35.1` 之后。先预览，再应用。[预登记输入的上游 PR](https://github.com/the-omega-institute/trureturing-books-template/pull/319)

   ```sh
   ./tbook template update --layer upstream --to a9a76ccfdaaf0e1e1549adf3485f41c484cef1bb --dry-run
   ./tbook template update --layer upstream --to a9a76ccfdaaf0e1e1549adf3485f41c484cef1bb
   ```

2. 按本节的冲突处理步骤保留书库身份、自有文件登记和独立模板层。用该提交随附的工作流验证中间 PR，检查通过后合入默认分支，记下实际落地的 SHA。
3. 从包含该 SHA 的默认分支新建目标版本的升级分支，按本节运行 `./tbook template update --layer upstream --to v1.37.0`（换成所需发行标签）。在新 PR 的原生检查记录中核对基线包含中间更新，检查所选的 setup、book、publication 单元及汇总结果，通过后合入。[启用原生检查的上游 PR](https://github.com/the-omega-institute/trureturing-books-template/pull/326)

### 配置工具浏览器分片

在书库自己的 `site.toml` 中设置分片上限。例如，最多派发三个工具浏览器作业：

```toml
[ci]
tool_browser_shards = 3
```

该值须为正整数，缺省为 8。计划器按实际选中的测试类分片，每个类执行一次。空选择跳过浏览器作业和安装。配置变更在下一次选测时生效。

模板源仓负责共享工具的浏览器回归。下游根据可见书籍使用的 HTML、EPUB、脚本图、Slidev、立体影片和可视化选择相应的浏览器回归。隐藏的参考书仍可供有明确依赖的可见书籍套件读取。解隐藏会选择新增可见书籍的校验和构建。影片、静帧及书籍可视化各自沿用现有分片规则。

下游的变更前后都没有可见书籍、自定义站点页面或 `static/` 内容时，书库只按显式依赖检查模板托管范围外的独立稿件或证明文件。模板与工具改动以及活跃书库中的未知路径仍按原有规则选测。

## 3. 自动升级 PR

`.github/workflows/template-sync.yml` 每周检查模板的新版本，执行升级并开 PR（分支 `template-update/<version>`）；PR 标题使用 `chore(template): …`，有冲突时在摘要中标注 `[conflicts]`，`.template-new` 文件一并提交供合并。没有更新的发布时（见第 2 节，不会倒退）什么也不改，不开 PR。在 PR 分支上删掉了不需要的新托管文件时，用合并提交合入，不要 squash（见第 2 节），否则下一次运行会重新安装它并再开 PR。模板仓库至少发布过一个版本（tag `vX.Y.Z`）后它才会工作。

令牌：

- 只用 `GITHUB_TOKEN` 时，需在 Settings → Actions → General 勾选 “Allow GitHub Actions to create and approve pull requests”；这样开的 PR 不会自动触发 CI，且升级若改动 `.github/workflows/`，推送会被 GitHub 拒绝（工作流会给出说明后失败）。
- 推荐在仓库 Secrets 中设置 `BOT_TOKEN`：细粒度令牌，Contents、Pull requests 与 **Workflows** 均为读写。

## 4. 改进托管文件

不要在书库中长期修改托管文件：把改进提交到模板仓库（流程见 `skills/template-update/SKILL.md` 的 B 节），发布新版本后再升级回来。

## 5. 不是从模板创建的仓库

已有仓库也可以接入：

1. 从模板的一个发布（通常是最新版 `vX.Y.Z`）复制 `tbook`、`tools/` 与 `template.toml` 到仓库根目录，并提交。不需要复制 `template-manifest.json`：升级会写入它。
2. 运行：

   ```bash
   ./tbook template update --source https://github.com/the-omega-institute/trureturing-books-template.git --to vX.Y.Z
   ```

   `--to` 取第 1 步复制的版本（复制的是最新版时可以省略）。结果：
   - 其余托管文件（`theme/`、`skills/`、`docs/`、`.github/workflows/` 等）全部新增；复制来的文件与该发布相同，保持不变。
   - 仓库已有、内容不同的同名托管文件（例如自己的 `.gitignore`）是冲突：保留你的文件，模板版本写在旁边的 `<file>.template-new`，命令以退出码 3 结束。逐个合并后删除 `.template-new`。
   - 若第 1 步也复制了同一发布的 `template-manifest.json`，同样可行：仓库历史中从未有过的托管文件照样新增；已有的同名文件则记为“保留的本地改动”，不写 `.template-new`。
3. 按 `skills/book-new` 补齐 `site.toml` 与 `books/`，运行 `./tbook template status` 与 `./tbook check`，提交。

## 6. 用 git 合并模板与示例书

有的书库不（只）用 `./tbook template update`，而是把模板仓库加为 git 远端，直接合并它的发布 tag 或分支：

```bash
git remote add --no-tags template https://github.com/the-omega-institute/trureturing-books-template.git
git fetch template main "+refs/tags/v*:refs/template-tags/v*"
git merge refs/template-tags/vX.Y.Z   # 从 “Use this template” 创建的书库与模板没有共同历史，第一次合并要加 --allow-unrelated-histories
```

模板的发布 tag 只取到 `refs/template-tags/` 下，不进书库自己的 `refs/tags`（`--no-tags` 让以后的 `git fetch template` 也不自动带回 tag）：书库的 `release.yml` 把推送的 `v*` tag 当作全部书的发版，`git push --tags` 会把模板的版本 tag 当成书库的发版推上去；与书库自己的 tag 同名时（两边都有 `v1.0.0`），`git fetch template --tags` 还会以 “would clobber existing tag” 失败，`git merge v1.0.0` 合到的则是书库自己的提交。以后每次升级重复后两行（不再需要 `--allow-unrelated-histories`）；要合并模板尚未发布的改动，用 `git merge template/main`。

这样合并会带来模板的全部改动，包括 `books/example-*` 下的示例书。示例书被删掉的书库，每当模板改动示例书，合并就在这些文件上冲突（modify/delete），每次都要手动处理。所以**隐藏示例书，不要删除**：在 `site.toml` 的 `[books]` 中设

```toml
hide = ["example-*"]
```

隐藏的书留在 `books/` 中，随合并照常更新，但检查、钉版、构建、站点与发版都当它不存在（`docs/ARCHITECTURE.md` §2.1）；模板以后新增的 `example-*` 示例书也自动隐藏。设好后运行 `./tbook check`（输出一行列出隐藏的书）与 `./tbook pin --refresh`（从锁文件中删去只被示例书引用的声明）。已经删掉示例书的书库，可以先 `git checkout template/main -- books/example-monograph`（或合并时按模板版本解决冲突）把它取回，再隐藏它。

书库自有的文件（`site.toml`、`trureturing.lock.json`、`README.md` 等，§1）在模板里也有自己的版本，git 合并时可能冲突：保留书库的版本（必要时参考模板的改动，例如 `site.toml` 新增的配置项）。锁文件只由工具写：解决冲突后运行 `./tbook pin --refresh`。

## 当前 pin 的单一来源（0.5.0）

0.5.0 向后兼容旧链接和视频清单。迁移仅把可视化里已带 `data-lean-gid` / `data-trureturing-path` 的 trureturing `href` 换成 `#`；构建和 `tools/node/viz-server.mjs` 仍给出精确永久链接。迁移幂等，不改无标记链接或历史档案。

可选的内容迁移：按 `docs/AUTHORING.md` 把当前版本与审计表的行号、摘要改为保留链接标签；幻灯片用 `<PinnedCommit />`。视频若此前每次 pin 都复制 `subject_commit`，核对历史后改用 `publication_basis: "pinned"`；真正记录制作历史的 `subject_commit` 保留。可视化生成器只提交书的拓扑与引用关系，当前 repo/commit/line/kind 由生成的 `assets/trureturing.json` 解析。所有格式的精确提交仍进入构建输出，历史比较不迁移。


## 模板层

第二个模板不必分叉上游。下游自有的 `template.d/<name>.toml` 使用与
`template.toml` 相同的 `[template]`（`name`、`repo`、`version`、可选 `tag_prefix`）
与 `[managed]` 配置；`name` 必须与文件名相同（小写字母、数字、连字符；`upstream` 保留）。
`template.d/<name>.manifest.json` 由同一工具生成，格式与上游清单相同。
层的源仓库可以是从上游模板创建的仓库，也可以仅包含该层的文件与配置。

```toml
# template.d/example.toml：位于模板层的源仓库
[template]
name = "example"
repo = "owner/example-layer"
version = "1.0.0"
[managed]
paths = ["docs/layer-example/", "skills/layer-example-write/",
         ".github/workflows/layer-example-check.yml"]
```

上游为层预留 `docs/layer-<name>/`、`skills/layer-<name>-*`、
`.github/workflows/layer-<name>-*`；它们不进入上游清单，也不由上游升级写入或删除。
层还可以认领未被上游或其他层使用的路径，但不能认领上游托管路径、书库自有路径
（包括 `books/`、`site.toml`、`PROJECT.md`、`template.d/`，以及排除路径 `docs/project/` 与 `skills/local-*`），或另一层的命名空间。
路径认领按整个目录检查，即使尚无文件也会拒绝重叠；`--force` 不绕过此边界。
层配置及清单是命令单独管理的元数据，不列进层的 `[managed].paths`。

```bash
# 源仓库维护者：在含 tbook 的仓库中生成并检查清单
./tbook template manifest --layer example
./tbook template manifest --layer example --check
# 若层的源仓库不含 tbook，可指定该目录并调用已有工具
TBOOK_ROOT=/path/to/layer-source /path/to/tbook template manifest --layer example
# 下游使用者：也支持本地 git 仓库与普通目录作为来源
./tbook template install example --source https://github.com/owner/example-layer.git
./tbook template status                         # 上游与所有已安装层
./tbook template update --dry-run               # 各来源最新稳定版的升级预览
./tbook template update                         # 先升级上游，再升级各层
./tbook template update --layer example --to v1.1.0
./tbook template update --layer upstream --source ../upstream
./tbook template list --json                    # 供工作流发现各来源
```

有多层时，`--source`、`--to` 必须同时用 `--layer upstream|<name>`，以免把一个来源用到所有层。
安装也支持 `--dry-run`，不会写入配置、清单、摘要或迁移。每层独立做三方比较、
`.template-new` 冲突（退出码 3）、git 历史判断与“从不倒退”的发布选择，规则与第 2 节相同。
摘要为 `build/template-update-<name>.md`；上游摘要路径不变。
层的版本迁移放 `docs/layer-<name>/migrations/vX.Y.Z.py`，变更记录放
`docs/layer-<name>/CHANGELOG.md`。迁移以新的 Python 进程运行，导入消费仓库的
`tbook`；与上游迁移一样，只从信任的源运行，迁移负责保持自己的所有权边界。

`template-sync` 每周发现已安装层，对上游及每层从同一基线分别开一个 PR；层分支为
`template-update/<name>/<version>`，上游仍为 `template-update/<version>`。
源仓库不为自己开升级 PR。层需按自己的 `tag_prefix` 发布版本 tag（默认 `vX.Y.Z`）；从上游模板创建的层源仓库宜用独立前缀，以免触发书籍发版工作流。没有正式发布时只提示、不开 PR。
手动 workflow 的 `layer` 输入可选一个来源；多层时填写 `to` 必须也选 `layer`。默认都留空，逐来源取最新正式发布。

此前未列在旧/新清单中的托管目录文件只会在 `status` 显示为“多出”，升级保留它们：
`plan_update` 只遍历两份清单文件名的并集。若上游以后新增同名文件，会按新增冲突处理。
层预留前缀使所有权明确，避免这种未来碰撞；上游升级也不复制源仓库的 `template.d/`。

### 由模板层提供项目页面

从 v1.30.0 起，中间模板可以在 `template.d/<name>.toml` 的 `[managed].paths` 中认领
`pages/chrono/` 一类独立目录并分发首页、子页和样式。宿主在自己的 `site.toml` 中选择
`homepage = "pages/chrono/home.html"` 并用 `[site.mounts]` 把该目录发布到 `project/`。
生成书目使用 `library/`。可通过 `stylesheet = "project/site-theme.css"` 让书目和书籍浏览入口使用同一主题。
宿主也可以把自己的首页放到 `pages/local/`，修改 `homepage` 指向该文件，继续通过层安装和更新其余页面与样式。
完整配置见 [站点结构](ARCHITECTURE.md#6-站点结构_site)。

### 挂载 Nyx Assistant SDK 已构建的官网

在 SDK 的现有检出中运行其网站工作流使用的 `npm ci` 和 `npm run build:site`。
在站点宿主运行 `./tbook build site` 前，把这次构建完整的 `site/dist/` 放到宿主仓库的
`site/dist/`。在宿主配置中添加：

```toml
[site]
homepage = "pages/home.html"

[site.mounts]
sdk = "site/dist"
```

在 `pages/home.html` 使用 `<a href="sdk/">Nyx Assistant SDK</a>` 提供入口，或使用相对地址
`sdk/` 跳转。SDK 原有的语言页、样式和脚本一起发布，在项目 Pages 前缀下继续使用自己的相对路径。
用 `./tbook serve` 预览 `/<repo>/sdk/`、`/<repo>/sdk/zh/` 和 `/<repo>/sdk/en/`。
SDK 的生产命令与输出路径见其 [网站工作流](https://github.com/ChronoAIProject/nyx-assistant-sdk/blob/dev/.github/workflows/pages.yml)。
