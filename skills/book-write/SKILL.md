---
name: book-write
description: 撰写或修改书籍各语言版本的章节时使用：保持正文浅层流畅、概念依赖 DAG 顺畅与大节下沉附录、保留最强真实表述与禁止流水账，形式化定理证明从简，定理环境、Lean 引用、数学、交叉引用、媒体嵌入的写法，多语言逐条对齐，以及 Lean 优先、带 DOI 或源仓库的书面证明与形式化请求登记规则。
---

# 撰写章节

## 适用范围

**用**：写新章节、改正文、加定理/定义/例子、翻译另一语言版本、在章节里嵌入可视化/视频/幻灯片。

**不用**：新建书或章节文件（`skills/book-new`）；让一条新定理在 Lean 中成立（`skills/theorem-formalize`）；导出与排错（`skills/book-export`）。

**权威**：语法与校验规则以 `docs/ARCHITECTURE.md` §3–§4 和 `./tbook check` 的实际输出为准；与本文件冲突时，本文件是 bug。

## 先读

- `docs/ARCHITECTURE.md` §3（写作语法）、§4（校验）
- `docs/AUTHORING.md`（完整写作手册与示例）
- 本书 `book.toml`（语言版本、第一个为权威版本）与 `<lang>/SUMMARY.md`
- `books/example-monograph/`（每种写法都有示例；本书库用 `site.toml` 的 `[books] hide` 隐藏了示例书时，它仍在原处；删掉了时，看模板仓库中的同一目录）

## 硬规则

1. **显式区分验证状态。** `theorem / lemma / proposition / corollary` 默认带 `lean="<GID>"`，且锁文件解析为 Lean `theorem`。先检索并优先引用匹配的冻结 Lean 声明。仅在没有匹配验证、源文有书面证明时，用 `status="written-proof" proof="<proof-id>" doi="<裸 DOI>" source="<原文定位>" request="<issue URL>"`；没有 DOI 的新论文省略 `doi` 并填 `repository="<源论文仓库 HTTPS 地址>"`，不得带 `lean`，每个语言版本必须有同 id 的非空 proof 块（可跨章）。只有真正开放的结果才用 `conjecture/problem`。书面证明由作者评审负责，工具不检查数学正确性或自动判定是否已有匹配 Lean 证明。必须在 trureturing-requests 搜索复用或新建 issue，并用英文标题、正文与评论登记书籍用途、源仓库和书库仓库，标题与标记见 `docs/FORMALIZATION-REQUESTS.md`。见 AUTHORING §2。
2. **陈述要忠实。** Lean 验证结果的书面陈述必须与 Lean 声明一致；written-proof 结果必须忠实于源文的陈述与论证（改写须保持同一结果；特例或变体只作明确比较，不当作该结果的验证）。引用 Lean 前先读源文件（锁文件里有行号：`./tbook check` 通过后，链接指向 `blob/<commit>/<module>.lean#L<line>`）和 trureturing 的 `Blueprint/<module>.md`。不夸大：存在性定理不写成算法，反例不写成“最小反例”。
3. **证明块按证据负责，形式化推导从简。** 对带 `lean="<GID>"` 的定理，完整形式推导已由 Lean 内核检查，`proof` 块可选，或压缩为数句讲清核心几何／概念机制的直觉骨架并以固定结语收束（不在正文粘贴数十至上百行机械代数展开、穷举分案或 Lean 策略步骤；是否省略该 `proof` 块须在所有语言版本保持一致）。`status="written-proof"` 的关联 `proof` 块必须忠实完整给出源文论证并注明出处，由作者与评审核对，不得删弱，也不得声称由 Lean 检查。
4. **多语言逐条对齐。** 每个语言版本的章节文件名、顺序相同；每章的环境序列（种类、`#id`、`lean`、`status`、`proof`、`doi`、`source`、`request`）与媒体序列完全相同。先改权威版本（`editions` 的第一个，默认中文），再同步其他版本。英文要自然、准确，不逐字硬译。
5. **颜色与徽章有语义。** `LEAN ✓`（绿）只由构建根据锁文件生成；锁文件不能把所引 GID 全部解析为 Lean `theorem` 时，构建显示红色 `UNVERIFIED`（`./tbook check` 报错）。正文里不要手写“已验证”“✓”之类的标记，也不要写“已冻结”，除非它就是指构建生成的账本。
6. **守住概念依赖 DAG、保留最强表述、不写流水账，大节下沉附录、章节按主题归位。** 编号主章只承担中心问题、直觉图像、手算例子、最强核心定理与简明证明骨架，按前置概念依赖（DAG）由浅入深展开，尽量避免早章硬依赖晚章才定义的概念，保持浅层可读（遵守 `book.max_chapter_depth`，如设为 `2` 则至多到 `X.Y.Z`）；不按研究、形式化或 PR 提交顺序往页末、章末或书末顺手追加结果与新章节。同族命题在证据允许范围内保留数学上最强的真实表述，吸收或删去已被覆盖的早期弱特例与冗余中间引理；章首导言用 3–5 条主题脉络概述全章，不堆砌数十个 GID 或锚点清册。新增、加强或整理结构时先判归属（深化既有命题直接原位融合；独立推进主线的子论题按学科主题与 DAG 顺序归入对应主章并用 `--before`／`--after` 放入逻辑位置，严禁把收官总纲章当作万能杂物筐；超长技术节、多页引理链、参数族变体与资源账本一律下沉至 `[numbering.unnumbered]` 专题附录，正文只留核心结论、直觉说明、主线实验／静图与流畅过渡，下沉或微调顺序时保留原文件名、`#id`、`lean` 属性、既有锚点与作者原声，不做推倒重写；阶段性副产物留上游或 Issue，不必强行入书）；确定入书则交代动机与双语前后过渡，并收束已被覆盖的旧段落。若专著设有 `book.max_chapters` 或 `book.max_chapter_depth` 上限，不得突破；技术体量膨胀时优先下沉专题附录而非轻拆新书。禁止连续堆砌孤立的“定理—证明”清单、在正文中泄露工作流或批次过程、为规避页长在主章内层层套娃切出四五级子页，或为单条零散结果切出微型子页。详见[写作手册“论证结构与禁止流水账”](../../docs/AUTHORING.md#论证结构与禁止流水账)、[“正文流畅与超大技术节下沉附录”](../../docs/AUTHORING.md#正文流畅与超大技术节下沉附录)与[“新增章节与子节的归位原则”](../../docs/AUTHORING.md#新增章节与子节的归位原则)。

引用编号条目、冻结声明、论文、外部源码和图表时，按[写作手册第 4 节](../../docs/AUTHORING.md#4-引用与链接)选择写法。同步译本时核对引文的作品、版本和原文定位。

## 写法速查

```markdown
::: {.theorem #thm-name title="标题" lean="D5/S1/Deficit/DeficitThreeValued.deficit_three_valued"}
陈述 $c(v_1,v_2)\in\{-1,0,1\}$。
:::

::: proof
思路……完整证明由 Lean 内核检查。
:::

::: {.definition #def-name title="…" lean="D5/S1/Deficit/DeficitInteger.deficit"}
:::

::: {.problem #prob-name title="…"}
尚未解决的问题；不要带 lean。
:::

见 [@thm-name]；Lean 名为 [`deficit_three_valued`](lean:D5/S1/Deficit/DeficitThreeValued.deficit_three_valued)。

![图注](../assets/figure.svg)

::: {.viz src="golden-carry" height="560"}
图注。
:::

讲到某个情形的那句话，下面紧跟引用它的实验卡。

::: {.viz src="my-viz" preset="half" height="500"}
**一句标题。** 引用可视化的一张实验卡，贴在讲到它的那句话旁边（见 `skills/book-viz`）。
:::
```

- 长章拆分先按 `docs/AUTHORING.md` 的“章节命名与长章拆分”与“正文流畅与超大技术节下沉附录”操作：主线子节用 `new-chapter --parent` 在 `book.max_chapter_depth` 内建立浅层结构；若某节因长证明链或参数族展开变得臃肿，改为在正文保留结论、直觉、主线媒体与过渡，将完整技术子树下沉至 `[numbering.unnumbered]` 专题附录（保留原文件名、`#id`、`lean` 与既有锚点，双语同步调整目录与显示编号）。
- 本书设置了 `book.max_page_lines` 时，改完用 `./tbook check --page-lines-only --book <slug>` 离线核对全部版本；CI 检查新增或变更后的整份 Markdown，配置变更复查该书。超限时先判断是主线内容还是技术推导：主线内容按完整论题拆浅层子页，超长技术证明与细密分支直接下沉专题附录，同步双语与链接，不拆断证明、不靠压行规避，也不在编号主章内为凑行数层层套娃或切出微型子页。
- 每页一个一级标题，文字与本语言的 `SUMMARY.md` 一致；页内标题不跳级，各语言保持相同的层级序列。编号和分隔符按整本书的约定统一，子页面编号沿目录层级继续；改已发布标题时保留原片段 id。不要把标题校验警告留到导出后才处理。
- 形式结论、定义、开放条目必须有 `#id`；id 一经发布不要改（外链依赖它）。
- 数学：行内 `$…$`，块级 `$$` 独占一行、前后空行；不用 `\(`、`\[`。
- 标题（`title="…"` 与 SUMMARY 章节标题）是行内 Markdown：`$…$` 外写 `C\*-代数`、`\$5` 时各端都显示 C*-代数、$5；不要在标题里用强调或行内代码（`docs/AUTHORING.md` §2）。
- 待补的图或链接可以先放在 HTML 注释 `<!-- … -->` 里：注释内容不输出，也不检查。行内注释可以跨行，但要在同一段落内闭合；否则 `<!--` 是普通文字（`docs/AUTHORING.md` §4）。
- 代码块中的链接、`[@id]` 与公式照原样显示、不检查；列表项里的缩进代码要比项的内容再缩进四格（`1. ` 下七格），代码块前空一行。
- 图片放 `books/<slug>/assets/`，各语言共享；只在一种语言里出现的图放该语言目录。
- 媒体块（`.figure`、`.viz`、`.film`、`.slides`）各自紧跟讲到它的那句话，相邻两块之间要隔着正文；只隔着空行或注释的两块，`./tbook check` 报出这一对的种类、`src`（实验卡带 `preset`）与行号。最常见的是不带 `preset` 的完整实验室紧跟同一页面的最后一张卡：把实验室挪到章末最后一段之后，或在两者之间用一句正文交代实验室多给了什么。

## 容易踩的坑

以下各条都来自实际写书时出过的问题；`./tbook check` 不会替你发现它们。

### 同一个公式要过三条链路

HTML 是 KaTeX，PDF 是 Pandoc 的 TeX→Typst 转换，EPUB 是 MathML。KaTeX 渲染正常不代表另外两端正确。

PDF 一端由 `tools/filters/typst-compat.lua` 负责与 KaTeX 保持一致：空格（`\;`、`\!`、`\,=\,` 两侧的自动间距）、竖线与范数（`\lvert`、`\|`、`\norm{x}^2`）、算符名（`\operatorname`、`\Tr`）、定尺寸括号（`\bigl(`）、分式（嵌套、`\tfrac`、`\dfrac`）、多符号重音、`\mathbin{…}`、`\xrightarrow{…}`、`smallmatrix` 等都按 TeX 的含义排。正文照常写 LaTeX，不要为了 PDF 改写公式。仍需留意的只有这几条：

- **Pandoc 不认识的命令会让整条公式原样印成 TeX 源码。** `\over`、`\genfrac`、`\tiny`、未在 `TEX_MACROS` 登记的自定义宏都属此类；构建不失败，只在日志里留一行 `Could not convert TeX math`。`./tbook check` 用 KaTeX 判断，发现不了。
- **定尺寸命令只用于括号。** `\bigl( … \bigr)`、`\Bigl| … \Bigr|` 没有问题；`a\big/b` 在 EPUB 中生成带 `maxsize` 的 `<mi>`，epubcheck 报 RSC-005。写 `\frac{a}{b}` 或普通的 `/`。
- **`\mathcal` 只套大写字母。** 小写字母在 HTML 的字体里没有花体，退回斜体；PDF 的字体有，两端字形不同。
- **一行里并排几个等式的独立公式要分行。** 用 `aligned` 显式换行（源码换行不产生公式换行）；这类公式在手机宽度和 PDF 定理框里最先出问题。表头也尽量短：宽表靠容器横向滚动，页面本身不应出现横向滚动条。

改动了公式就三种产物都构建一遍（`./tbook build html pdf epub --book <slug>`）。发现 PDF 与 HTML 排得不一样时，不在正文里绕开，而是修转换：给 `tools/filters/typst-compat.lua` 加一条规则，并在 `tools/tests/test_pdf_math.py` 里加一条按排版结果实测的用例，回馈模板（`skills/template-update`）。排查方法见 `skills/book-export` 的排错清单。

### 写“文献结果”之前先搜冻结库

把源文已证结果写成显式 written-proof 之前，先在所钉提交上搜索匹配的冻结声明；真正未证才用 conjecture。经典结论常常已经冻结，只是换了名字，或以有限维、固定参数、等价改写的形式出现。trureturing 每个 `D5/**/*.lean` 文件头有一行英文 `digest:` 摘要：

本地上游默认使用 `~/trureturing`；用户显式指定时先将该路径设为 `TRURETURING_DIR`，否则沿用已有值。后续形式化与钉版继续使用这个目录。

```bash
export TRURETURING_DIR="${TRURETURING_DIR:-$HOME/trureturing}"
T="$TRURETURING_DIR"
C=$(python3 -c "import json; print(json.load(open('trureturing.lock.json'))['commit'])")
git -C "$T" grep -n -i -E 'digest: .*(stinespring|trace distance)' "$C" -- D5
git -C "$T" cat-file -e "$C:Golden/Frozen/state/<模块路径>.lean.json" && echo frozen
```

- 关键词用英文术语及其变体：人名、对象名、结论的形状（`contract`、`no continuous section`、`iff critical line`）都试。
- 也搜本书自己：`grep -rn '<声明名或关键词>' books/<slug>/ trureturing.lock.json`。别的章节可能已经引用了同一结论的更一般形式，这时注记里不能再把它列为未形式化，应改为交叉引用。
- 找到的若是特例或等价改写，就照它的原样引用，并在正文写明它与经典表述之间还差哪一步、那一步仍是文献结果。
- “猜想 ⟺ X”这类冻结定理是等价改写，不是证明：定理框里写等价，`conjecture` 环境照旧保留，正文明说猜想仍然开放。

### 忠实陈述最容易漏掉的细节

- **Lean 的全函数约定。** 除以零得 `0`、`Real.log 0 = 0`、`ZMod` 的 `.val` 取标准代表元、自然数减法截断。陈述涉及这些边界时，把约定写进定义或紧随其后的说明，否则书面陈述在边界情形与 Lean 不一致。
- **模块里的局部实例与记号。** 同一个 `‖·‖` 可能是算子范数，也可能是模块用 `local instance` 指定的希尔伯特—施密特范数；`star`、`•`、`*ᵥ` 同理。读源文件的 `open`、`variable` 与 `local instance`，不要只读定理那几行。
- **库里的命题名照定义展开。** 引用 Mathlib 的命名命题（如 `RiemannHypothesis`）时写出它的定义；它与教科书表述的等价若依赖未形式化的事实，要说出来。
- **Lean 没有陈述的推论不能冒用 Lean 徽章。** 模块文档写明“不陈述某推论”时，不能把该推论当作 Lean 已验证；没有 DOI 的新论文必须以源论文仓库地址作为来源，满足书面证明与请求登记要求时才可使用紫色定理框。

### 精简、合并或移动章节时的测试与锁文件安全

- **先查可视化测试依赖再动 `#id` 或媒体附近结构。** 不少可视化浏览器测试会直接读取章节源码并正则匹配特定 `#thm-…`、`lean="…"`、`.viz` 顺序或文件名。精简、合并、删节或把小节下沉到附录前，先查 `books/<slug>/viz/tests/dependencies.json` 与关联 `.test.mjs`，避免无意破坏已有断言。
- **妥善处理唯一 `lean:` 引用，避免无谓搅动锁文件。** 删除或合并定理环境时，若它是全书对某条 GID 的唯一引用，`./tbook check` 会报告未使用的锁条目。重构阶段若仅整理正文且不计划改锁，可保留必要的行内 `[声明名](lean:…)` 说明；若确认该引用不再需要，再显式运行 `./tbook pin --refresh` 同步清理 `trureturing.lock.json`。

### 手写的计数、清单与数值

- 删除手工维护的全书计数、排名、声明表与统计地图；需要展示时用 `::: {.stats src="summary"}` 选择编译视图（另可选 `evidence`、`environments`、`kinds`、`chapters`、`pages`、`declarations`、`reuse`），默认嵌入表格，`display="link" format="html|markdown|csv|json"` 链接独立产物，索引与复用表可按 `group` 筛选。下游自行选择；命令行用 `./tbook stats --book <slug> --write` 按需导出，不把统计写回受版本管理的正文、图注、幻灯片或程序。旧统计的核对使用 `./tbook stats --book <slug>` 或 `stats.collect(book)` 的正式解析结果。已有 `[derived]` 生成器时，增删引用后运行 `./tbook sync --book <slug>`，修改生成器的论述模板，不手改生成结果；`./tbook check` 会只读检查新鲜度。方法见 `docs/AUTHORING.md` 的“统计与派生产物”。避免在散文中重复罗列会随正文变动的总数和排名；保留的人工计数仍须逐语核对。
- “GID—源码行—摘要”这类对照行从 `trureturing.lock.json` 生成，不手抄。
- 算例里的数值独立复算；写“四舍五入到所示位数”时确实是四舍五入而不是截断。各语言版本的数字应当逐个相同，而环境对齐检查不比较数字：把两版同一环境里的数字序列抽出来比对一次。

## 步骤

1. 确认要写的每条形式结论在 trureturing 中已有冻结声明：在 trureturing checkout 中搜索 `D5/`，或读 `Golden/Frozen/state/<module>.lean.json`。没有 → 若源文有证明，按 DOI 或源论文仓库地址、原文定位和对应 issue 登记显式书面证明，并关联每版证明；若确实开放，用 conjecture/problem。需要内核验证且已获授权时再走 `skills/theorem-formalize`。
2. 在权威版本中写作；新增 GID 后运行 `./tbook pin --refresh`（不移动提交，只解析新引用）。
3. 同步其他语言版本（同样的 id、lean、顺序）。
4. `./tbook check` 必须 0 错误；处理警告（未列入 SUMMARY 的文件、未使用的锁条目）。只改正文文字（含定理环境属性、交叉引用及随之的钉版）时，本地验证到这一步与第 5 步的构建为止，不运行 `./tbook test`：受影响的浏览器套件、影片、幻灯片与导出检查由 PR 的 CI 执行（`CLAUDE.md` 第 8 条）。
5. `./tbook build html --book <slug>`，检查构建日志与适用的自动检查结果。改动了公式或表格时，`./tbook build pdf epub --book <slug>` 也要跑：epubcheck 的错误与 PDF 的转换问题只在各自的构建里暴露（见“容易踩的坑”）。普通正文修改不默认截图或打开页面逐一查看；仅在出现相关错误或警告，或任务明确要求视觉／版式检查与修复时，按 [book-export](../book-export/SKILL.md) 排查受影响页面。
6. 提交：说明改了哪些章节、新增了哪些 GID。提交说明与 PR 正文不写模型或生成工具的标识；创建 PR 的工具若在正文末尾自动追加了署名页脚，创建后把正文原样再保存一次，去掉它。

## 禁止

- 把未冻结结果当作 Lean 已验证；删掉 `lean` 而不声明 written-proof 与关联书面证明；编造 GID、改变数学来匹配声明，或把变体当作同一结果。
- 用绿色或手写 LEAN ✓ 标记书面证明；其紫色“书面证明 / WRITTEN PROOF”徽章由构建生成、不带链接、不计入 Lean 数量。
- 手改 `trureturing.lock.json`（只能由 `./tbook pin` 写）。
- 在本仓库写 `.lean` 文件或 Lean 证明。
- 让各语言版本的环境序列不一致，或只改一种语言。
- 把章节写成流水账、制造概念前向倒挂、抄录冗长机械形式推导或无脑追加章节：按时间顺序往页末粘贴孤立的“定理—证明”补丁、并列保留已被更强定理覆盖的弱特例、对已 Lean 验证定理复制大段机械代数或策略步骤、把章首导言写成几十条 GID／锚点清册、泄露研究批次或提交流水、为规避页长在编号主章下切出超出 `book.max_chapter_depth` 的四五级技术深树或空壳中转目录、为单条零散引理切碎目录新建微型子页，或无视主题归属、概念依赖 DAG 与 `book.max_chapters` 上限直接往书末及收官章末尾顺手堆叠新章新节。

当前版本来自 `trureturing.lock.json`，不复制 SHA 到源码。正文与审计表用 `docs/AUTHORING.md` 的保留链接标签；幻灯片用 `<PinnedCommit />`（复用主题的 `pinned`）；可视化锚点用 `data-lean-gid` / `data-trureturing-path` 和 `href="#"`，由构建与本地预览解析。动态声明数据可从 `../assets/trureturing.json` 取得（构建生成、本地预览从锁读取；不提交该文件）。真实历史版本仍按历史事实保留。钉版后复核摘要变化与媒体陈述，再重建；纯提交或行号变化不要求改正文或媒体源码。
