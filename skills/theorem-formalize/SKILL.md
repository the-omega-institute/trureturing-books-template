---
name: theorem-formalize
description: 书里要写一条 trureturing 中尚未冻结的定理时使用：先在 trureturing 仓库完成 Lean 形式化、Blueprint 与冻结，再回到书仓库钉版引用。本仓库不写 Lean。
---

# 让一条定理可以进书

## 适用范围

**用**：某条定理、引理、命题或推论在 trureturing 中找不到已冻结的 Lean 声明；或者已有声明的陈述与书中想写的不一致。

**不用**：声明已冻结、只是书中还没引用（直接写，见 `skills/book-write`）；升级所钉的提交（`skills/trureturing-pin`）。

**权威**：Lean 形式化的全部规则在 trureturing 仓库：它的 `CLAUDE.md`、`docs/develop/spec/golden-ledger-repo-spec.md` 与 `skills/codex-formalize/SKILL.md`。本文件只描述书仓库与 trureturing 之间的往返。冻结成员身份的唯一判据是 `Golden/Frozen/state/<module>.lean.json` 存在且列有该声明。

## 先读

- 本仓库：`docs/VERIFICATION.md`、`trureturing.lock.json`、`site.toml` 的 `[trureturing]`。
- trureturing：`CLAUDE.md`（尤其冻结律、检索顺序、文档是投影）、`skills/codex-formalize/SKILL.md`、`agents/CONTEXT.md`。

## 步骤

### 0. 先找，再写

1. 默认使用 `~/trureturing`；用户显式指定的路径或已有 `TRURETURING_DIR` 优先。用 `export TRURETURING_DIR="${TRURETURING_DIR:-$HOME/trureturing}"` 沿用选定位置；目录不存在时克隆到该位置：`git clone https://github.com/the-omega-institute/trureturing "$TRURETURING_DIR"`。核对上游工作区规则后，在该 checkout 中检索：`D5/` 的冻结声明，再查 `src/OmegaMath/`、它使用的 `src/OmegaInit/` 及钉版 Mathlib 的对应声明。后续 skill 与钉版步骤继续使用同一变量，不重新选择路径。
2. 找到 → 记下 GID（`<模块路径>.<声明名>`），确认 `Golden/Frozen/state/<模块路径>.lean.json` 里有它且 `kind` 为 `theorem`，回到本仓库写作即可。
3. 找到但陈述不同 → 判断书中陈述能否作为它的忠实特例或推论；能，就在 trureturing 里补一条小定理（仍走下面的流程），不要在书里“近似地”引用。

源文已有证明、只是尚无匹配 Lean 验证时，先按 `skills/book-write` 保留显式书面证明状态；有 DOI 时引用 DOI，没有 DOI 的新论文引用源论文仓库。
按 `docs/FORMALIZATION-REQUESTS.md` 搜索并复用已有 issue，用英文正文或评论登记本书用途，标题也用英文，没有匹配项才新建；这不自动授权上游 Lean 工作；需要形式化且已获授权时才继续。冻结了陈述同一结果的声明后，
在所有语言同步删掉 status、proof、doi、source 与 request 属性、添加 `lean` 并复核原书面论证；既然完整形式化推导已由 Lean 内核检查，同步将过长的机械书面推导精简为数句直觉证明骨架（或各语言同步省略纯机械步骤），保留清晰思路与固定结语，不再把大段形式化计算留在主线正文。

### 1. 在 trureturing 中形式化

在 trureturing 仓库按它的 `skills/codex-formalize/SKILL.md` 工作：写 D5 Lean 与 Blueprint Scribe，`lake build`、无 `sorry`、只用标准公理，经它的 CI 与评审合入 `dev`，并完成冻结（状态片写入 `Golden/Frozen/state/`）。

- 优先用 OmegaMath 构造证明。缺少可复用的通用定义或引理时，在 `src/OmegaMath/` 补齐，按主仓 `src/README.md` 对照钉版 Mathlib 的目录、命名空间与声明名。没有上游对应项的原创数学放在相邻专题目录，使用 `Omega original.` 标注。依赖 OmegaInit 的基础对象遵循其与官方 Lean Init 的对应规则。
- D5 保存面向书中命题的声明，导入所需的具体模块，直接应用通用证明，再走 D5 的冻结入口。例如齐次坐标的正整数缩放复用 `Omega.Projective.kappa_scale`。冻结标记取自 D5 声明自身的 `axioms`，来源库仅用于定位实现。
- 在 PR 说明里写明这条定理将被哪本书的哪一章引用。
- 不要为了书的措辞去扭曲形式陈述；书跟随 Lean，不是反过来。

### 2. 回到书仓库

1. `./tbook pin` —— 跟随 `site.toml` 中的分支（默认 `dev`）移到含新冻结状态片的提交；或 `./tbook pin <sha>` 钉到确切提交（完整或缩写 SHA）。该提交必须已在 `dev` 上：PR 尚未合入时，其 head 提交会被拒绝（trureturing 只在 `dev` 上执行冻结律）。
2. 阅读 pin 报告：除了新增的 GID，若有“module statement digest changed”，按 `skills/trureturing-pin` 复核受影响的定理文字。
3. 在章节中写 `::: {.theorem #thm-… lean="<GID>"}`，所有语言版本同步。按 `skills/book-write` 保留证据支持的最强真实表述并收束已被覆盖的弱特例；`proof` 块只留简明直觉骨架加固定结语（或双语同步省略机械推导），不把冗长代数展开或 Lean 策略步骤搬进正文。
4. `./tbook check` 0 错误；提交时把 trureturing 的 PR 链接写进提交说明。

### 3. 定期深度验证

`./tbook check` 读取冻结状态片（快、每个 PR 都跑）。发版前或每周由 `.github/workflows/lean-verify.yml` 生成 Lake 工程，对每条被引用的声明重新检查存在性、所在模块、种类与公理闭包（仅 `propext`、`Classical.choice`、`Quot.sound`）。本地可运行 `./tbook lean-project` 后按生成的 `README.md` 执行。

## 禁止

- 在本仓库写 `.lean` 文件，或把 Lean 片段当作“证明”贴进书里。
- 引用未冻结的声明、私有声明，或 `D5/*_Frontier/` 中的开放边界。
- 手改 `trureturing.lock.json`。
- 在 trureturing 合入并冻结前声称 Lean 验证。源文已有证明时可保留 theorem/lemma/proposition/corollary，显式用 `status="written-proof" proof="<proof-id>" doi="<裸 DOI>" source="<原文定位>" request="<issue URL>"` 且不带 `lean`；尚无 DOI 的新论文省略 `doi`，改填 `repository="<源论文仓库 HTTPS 地址>"`。每版关联非空书面证明；真正开放才用 conjecture/problem。紫色书面证明不带验证链接、不计入 Lean 数量。
- 编造 GID、改变数学，或用特例/变体冒充同一结果。最近的声明只作明确的比较来源，不填入该结果的 `lean`。
