# 写作手册 · Authoring guide

本手册面向书的作者（人或 agent）。语法规范见 `docs/ARCHITECTURE.md` §3；这里给出完整示例与常见问题。示例书 `books/example-monograph/` 用到了这里的每一种写法，`books/example-primer/` 是一本最简单的书（书库隐藏了示例书时它们仍在原处，见 §1）。

## 1. 一本书的组成

```
books/<slug>/
  book.toml          元数据
  zh/SUMMARY.md      中文目录（权威版本，默认）
  zh/*.md            中文章节
  en/SUMMARY.md      英文目录（文件名与中文一致）
  en/*.md            英文章节
  figures/           静态图：脚本 <name>.py 与它生成的 <name>.<语言>.svg
  assets/            共享图片（照片、截图等不由脚本画的图）
  viz/ films/ slides/  可选媒体
```

### 章节命名与长章拆分

每个章节页面使用一个一级标题，其文字与本语言 `SUMMARY.md` 中的链接标题一致（不含 `{#id}` 属性）；页内小节依次使用二、三、四级标题，不跳级。中英文的标题层级与顺序相同。整本书先约定是否手写编号、编号前缀和分隔符，再贯穿各章使用；模板不替作者选择语言或补编号。需要编号时，目录与一级标题都写完整显示名称，例如“第一章 标题 / Chapter 1 Title”、子章节“1.1 标题”，页内再从“1.1.1 标题”继续。无编号的写法同样有效，但不要在同一层混用。修改已经发布的标题前，为其补上原来的 `{#片段}`，保护现有链接。`./tbook check` 对目录与章标题不一致、缺少或重复一级标题、跳级以及各语言层级不同给出警告。

`SUMMARY.md` 是阅读顺序、父子关系和显示编号的唯一依据；文件名里的数字是稳定的编辑标识，发布后不要随意重排改名。推荐把同一语言的章节平放在版本目录，拆分时共享图片的相对地址无需变化。

| 单元 | 文件名示例 |
| --- | --- |
| 书籍入口／目录 | `README.md` / `SUMMARY.md`（保留大小写） |
| 主章 | `ch02-projections.md` |
| 子章节 | `ch02-s01-inner-products.md` |
| 更深一级 | `ch02-s01-s01-examples.md` |
| 终章／附录 | `coda.md` / `appendix-a.md` |

数字至少两位；主题用简短、明确的英文 kebab-case，各语言使用同一文件名。命令拒绝空段、连续连字符、末尾连字符与路径分隔符；现有 kebab-case 名称仍可使用，不强制批量改名。目录层级用每级两个空格表示，和文件夹深度无关：

```markdown
- [第二章 投影](ch02-projections.md)
  - [内积](ch02-s01-inner-products.md)
    - [手算例子](ch02-s01-s01-examples.md)
- [第三章 旋转](ch03-rotations.md)
```

大章按独立论题拆分，不在证明、环境、公式、列表或代码块中间截断：

1. 主章文件保留章首标题、题记、导言与总览图，在导言后列出子章节链接，保留原章入口。
2. 用 `./tbook new-chapter <slug> <子章节文件名（不带 .md）> --parent <父章节> --title zh=… --title en=…` 同时创建各语言子章节；命令支持继续创建孙级章节。
3. 先从权威语言移动完整小节，再同步其他语言。原二级节标题改为子文件一级标题，其下标题相应升一级；每页只有一个一级标题，PDF/EPUB 会按目录深度恢复整书标题层次。
4. 保留所有环境 id、`lean` 引用和先后顺序、证明、公式、图注与媒体序列。主章与全部后代共享原主章的定理计数，例如 `2.1`、`2.2`，下一主章仍从 `3.1` 起。
5. 更新指向已移动小节的 `原章.md#锚点` 和跨页 `#锚点` 链接；文献式链接定义与脚注定义必须随使用它的正文移动。`[@id]` 由构建自动指向新的章节文件。旧章文件地址仍在，但已移动内容的旧片段地址需要更新；对已公开的外链应另行维护跳转。
6. 核对所有语言的目录层级和逐项对齐，运行 `./tbook check`、工具测试及 HTML/PDF/EPUB 构建，检查日志与适用的自动校验结果。普通导出页面仅在 [book-export](../skills/book-export/SKILL.md) 的视觉排查条件成立时查看，不默认遍历语言、主题和屏宽组合。依赖章节拓扑生成的数据或图件也须重新生成；可视化与静态图仍按各自 skill 看图。

#### 单页行数上限

在每本书的 `book.toml` 中设置正整数上限，例如：

```toml
[book]
max_page_lines = 1000
```

上限适用于该书所有已配置语言版本目录内的 `.md` 文件，包括子目录、`README.md`、`SUMMARY.md` 和未列入目录的页面。按完整源码的 LF/CRLF 行计数，空行、注释、公式和代码行都计入；末尾没有换行符的一行仍计一行，恰好等于上限通过。幻灯片等位于语言版本目录之外的 Markdown 不受此项限制。省略该字段保持原有书籍兼容；新建书籍默认显式设置 1,000 行。

`./tbook check --book <slug>` 检查该书全部页面；只审计行数可用 `./tbook check --page-lines-only --book <slug>`，不下载 Lean、不生成图件或安装导出工具。CI 在规划阶段对新增或修改的 Markdown 检查变更后的整份文件，超限就阻止后续任务：PR 比较实际合并树与第一父提交，主干推送比较事件的起止提交，删除文件跳过。修改 `book.toml` 时复查该书所有版本，修改 `site.toml` 时复查全部可见书籍；首次分支推送、全量或没有事件比较基准的运行检查全部可见页面。此检查不因缓存或既有覆盖证据而跳过，隐藏书籍沿用 `[books].hide` 规则。

超限时按论证组织处理：后续阅读依赖的内容拆成完整论题的子页，独立的参考表、补充推导或技术细节可移入附录；不把单次新增的一两条零散结果拆成孤立微型子页（见下节）。双语同步移动完整环境、证明及相邻媒体，并更新链接；不靠删空行、拼成长行或临时调高上限规避。

#### 主章数量上限

专著全书结构定型后，可在 `book.toml` 中设置顶层编号主章上限：

```toml
[book]
max_chapters = 39
```

`max_chapters` 为可选正整数（省略时不限），统计每个语言版本 `SUMMARY.md` 中带章号的顶层主章（`depth == 0` 且章号非空；前言、`[numbering.unnumbered]` 终章／附录与无编号后缀均不计入）。`./tbook check` 核对各语言版本是否超限；`./tbook new-chapter` 在不带 `--parent` 创建顶层主章时若已达上限会直接拒绝，提示按主题归入既有主章（`--parent`）或融合进既有小节。

#### 主章嵌套深度上限

为防止编号主章内因反复拆页滋生四五级技术深树、割裂主线阅读节奏，可在 `book.toml` 中设置编号主章的最大嵌套深度：

```toml
[book]
max_chapter_depth = 2
```

`max_chapter_depth` 为可选非负整数（省略时不限）：`0` 表示仅允许顶层主章，`1` 允许主章下设一级子节（`X.Y`），`2` 允许至多二级子节（`X.Y.Z`）。该上限仅约束编号主章及其后代；前言、无编号后缀以及 `[numbering.unnumbered]` 声明的终章与专题附录树均不受此限，以便将繁复的证明树与参数族变体集中在附录展开。`./tbook check` 会在对应 `SUMMARY.md` 行号报出每个超深条目；`./tbook new-chapter` 在编号主章下尝试创建超深子页时同样会在写入任何文件前直接拒绝，提示将技术分支下沉至无编号附录。

### 论证结构与禁止流水账

书是按读者认知与论证逻辑展开的专著，不是研究日志、形式化进度流水或 PR 追加清册。每一章与每个子页都应围绕明确的中心问题推进——先交代为何提出这个问题、直觉图像与透明算例，再落到形式陈述与证明，最后说明它把全书论证往前推了哪一步。

写作、修订与回写严禁以下流水账做法：

- **按时间顺序往页末、章末或书末粘贴。** 每完成一次推导、形式化或 PR，就在页末顺手写“再证得……”，或直接往最后一章末尾乃至全书目录末尾追加新节、新章，而不回到它所属的主题章节与论证位置。
- **违背概念依赖 DAG 的前向倒挂。** 在未核对前置概念依赖的情况下将高级专题硬塞进前章，导致早先章节反复前向依赖后章才定义的核心概念与对象，形成跨章循环引用或阅读跳崖。
- **连续堆砌孤立的定理—证明清单。** 接连排布多个定理、引理、推论或注记，缺少贯穿全节的主线问题、动机铺垫、几何或概念阐释以及承上启下的过渡。
- **只追加不整合、保留已被覆盖的弱特例。** 新结论加强、推广或修正了前文命题时，仅在旧文后面另起一段打补丁，或按推进顺序并列保留早期弱特例、中间辅引理与重复表述，而不回到原位融合成证据支持的最强真实表述并统一记号。
- **为已形式化定理抄录冗长机械推导。** 对已有 `lean="<GID>"` 内核检验的定理，仍在正文粘贴数十至上百行逐行代数展开、穷举分类或策略步骤，掩盖核心几何直觉与主线论证。
- **把章首导言写成声明清册。** 在主章导言或节览条目里堆砌超长串行清单，罗列数十个 Lean 声明名、锚点或局部引理，而非按 3–5 条主题脉络概述全章走向。
- **记录工作流水。** 禁止在书稿、附录、图注或仓库文档里按日期、会话、批次或提交逐项记述做过什么。把可复用的结果写回所属论证或规则。需要交接时，在原 Issue 或 PR 说明结论、依据与待解问题。
- **为规避页长在正文主章内层层套娃。** 当某节因长证明链、穷举分类或参数族扰动触及 `max_page_lines` 时，不断在编号主章下继续切出第 4、5 级子页或空壳中转目录页，把一整棵本应归附录的技术推导树硬塞在主线叙述中间，导致正文节奏断裂。
- **为单条零散结果切碎目录，或把收官章当作杂物筐。** 为了凑单页行数上限或图省事，临时新建只有寥寥几段的微型子页，或以“大一统／总结章什么都能装”为借口把分属算术、代数、算法、物理各专章的新课题统统塞进最后一章。

### 正文流畅与超大技术节下沉附录

主章正文负责把思想讲清、把直觉立住、把主线推进到底；专题附录负责承接完备但冗长的技术证明链、细密分类与参考账本。两者分工清晰，书才能同时做到学术严格与可读流畅。

- **正文与附录的分工边界：**
  - **留在正文**：本章中心问题与物理／概念动机、最透明的手算特例、推进主线的最强核心定理及其简明直觉证明骨架、服务读者直觉的关键静态图与实验卡，以及承上启下的自然过渡段。
  - **下沉附录**：多页连续技术引理链、穷举计数／分类／扰动参数族、形式化工程脚手架、细密资源账本，以及会压过本章主线叙述、滋生多篇平行证明子页或突破 `book.max_chapter_depth` 的超大技术节。
- **概念依赖 DAG 优先，保留原文风格做最小调整。** 规划或整理章节时，先梳理核心概念与跨章引用的有向依赖关系（DAG），尽量让定义与基础结构先于依赖它们的章节出场，减少硬性的前向引用倒挂。需要调整章节或子节顺序、合并弱特例或下沉流水账时，采用最小改动原则：保留作者原声、题记、主线叙事与行文节奏，不做推倒重写；同步维护各语言目录、过渡段与既有锚点。
- **形式化定理的推导从简，书面证明保持完整。** 对于已带 `lean="<GID>"` 的定理，完整形式化推导已由 Lean 内核检查，正文的 `proof` 块可省略，或压缩为数句直觉骨架（交代核心几何／代数机制，并以固定结语指向内核检查），避免抄录冗长的机械代数展开或穷举分案；删除或保留 `proof` 块须在所有语言版本完全同步以保持环境序列一致。与之相对，`status="written-proof"` 的书面证明与用于建立直觉的手算特例必须保持完整、忠实，不得删弱。
- **不动既定章架，优先下沉附录而非轻拆新书。** 成熟专著若因技术论证累积而显得厚重，应保持既有主章编号与叙事骨架完整连贯，把过大的技术节按专题下沉至 `[numbering.unnumbered]` 附录，不轻易为消化技术细节而把一本思想完整的专著强行拆成多本新书或大面积重排已发布章号。
- **下沉附录与结构精简的连贯性与稳定性契约：**
  1. **正文保持自洽流畅**：在原主章位置留下核心结论、直觉意义与指向专题附录的过渡段，不留突兀断层；主章导言保持 3–5 条按主题归类的简明脉络，不堆砌 GID 或锚点清单。
  2. **媒体与实验室就近留位**：支撑主线理解的静态图、实验卡与完整实验室留在讨论它们的正文句旁，且相邻两块媒体之间保留正文过渡；仅专属于该技术分支的独立实验室或图件随分支整体移入附录。
  3. **以 `[numbering.unnumbered]` 组织专题附录**：在 `book.toml` 的 `[numbering.unnumbered]` 注册专题附录（如 `"appendix-j.md" = "J"`），编写简明双语导言页交代所承接的主章位置与节内路线；附录子树不受 `max_chapter_depth` 限制，其定理环境自动获得独立前缀（如 `J.1`、`M.1`），不挤占主章计数。
  4. **保留文件名、锚点与证据不变，核对媒体测试与锁文件**：把既有子页从主章移入附录或调整顺序时，保留原文件名、环境 `#id`、`lean` 属性、书面证明字段与既有 `{#sec-...}` 锚点，避免外部链接与跨页引用失效；双语同步调整 `SUMMARY.md` 层级、一级／节内显示编号（如 `15.4.1 → K.1`）、同章顺移子节编号及受影响的交叉引用文字。删改或合并定理环境前，先核对 `books/<slug>/viz/tests/dependencies.json` 与对应 `.test.mjs` 是否断言特定 `#id`、`lean` 绑定或媒体顺序；若删除了全书对某条 GID 的唯一引用，按需保留行内 `lean:` 说明或显式运行 `./tbook pin --refresh` 清理未用锁条目。

### 新增章节与子节的归位原则

未来向书中引入新内容时，必须先通览全书各部（Part）与各章（Chapter）职责版图，严格按以下四级优先级落位，**绝不默认往书末或最后一章末尾追加**：

1. **优先级一：原位融合（不新建页面）。** 新结果若是对既有小节命题的深化、推广、等价刻画、反例补全或数值精化，直接回到该小节的自然段落融合改写，收束已被涵盖的旧表述并保持单页行数在 `max_page_lines` 以内。
2. **优先级二：按学科主题归入对应主章的逻辑位置（新建子节）。** 若新内容构成体量充实、中心问题独立且直接推进主线的完整子论题，先判定其主题真正归属哪一章（例如算术谱结论归算术章、代数与形式化基础归代数基础章、观察者机制归观察者章），再用 `--parent` 配合 `--before` 或 `--after` 插在该章论证链条的自然节点（基础铺垫之后、全章收束或跨章桥梁段之前），同时遵守 `book.max_chapter_depth`（不在编号主章内向四五级深层套娃）：

   ```bash
   ./tbook new-chapter <slug> ch05-s03-spectral-duality \
     --parent ch05-operators --before ch05-s04-synthesis \
     --title zh="5.3 谱对偶" --title en="5.3 Spectral Duality"
   ```

   插入后必须同步更新双语章首导言与相邻小节的承上启下过渡段；若插入导致后续子节显示编号顺移，一并核对同章标题与交叉引用。
3. **优先级三：大节与技术支线入专题附录、过程留上游。** 不直接推进章节主线或体量庞大、层级较深的技术证明链、穷举分类、参数族扰动、参考表与工程脚手架，一律按上节契约归入对应的 `[numbering.unnumbered]` 专题附录（如已设对应专题附录则直接归入其逻辑位置）；尚处探索铺路阶段的中间结论留在上游仓库与认领 Issue，不强行入书。
4. **优先级四：审慎增设顶层主章（受 `max_chapters` 与收官结构约束）。** 仅当出现既有任何主章都无法容纳的全新一级学科板块、且未触及 `book.max_chapters` 上限时，才可增设顶层主章，并须通过 `--before` 或 `--after` 将其放入全书部／卷架构的逻辑位置（通常位于收官总纲章与无编号终章 `coda` 之前，严禁排在收官章之后充当时间线尾巴）。若专著已达 `max_chapters` 上限或章节版图已定型，必须通过既有章节内部融合、超大技术节下沉专题附录或跨章主题重整吸纳新内容，不得突破章数上限，也不轻率另拆新书。

`./tbook new-chapter` 在不带 `--parent` 且未指定 `--before`／`--after` 时，会自动插在书末无编号附录与尾部 `[numbering.unnumbered]` 终章／圣殿／附录条目之前，防止新主章误落到终章或附录之后；但成熟书稿增补章节时应始终显式指定 `--parent` 及 `--before`／`--after`。

### `book.toml`

| 字段 | 说明 |
| --- | --- |
| `book.version` | 语义化版本，进入下载文件名与 Release |
| `book.editions` | 语言版本，第一个为权威版本，默认 `["zh", "en"]` |
| `book.max_page_lines` | 单个语言版本 Markdown 页面的最大源码行数，正整数；省略时不限，边界与 CI 范围见上节 |
| `book.max_chapters` | 单个语言版本 `SUMMARY.md` 中顶层编号主章的最大数量，正整数；省略时不限，前言与 `[numbering.unnumbered]` 条目不计入 |
| `book.max_chapter_depth` | 编号主章子树在 `SUMMARY.md` 中的最大嵌套深度，非负整数（`0` 仅顶层主章，`1` 允许 `X.Y`，`2` 允许至多 `X.Y.Z`）；省略时不限，前言、无编号后缀与 `[numbering.unnumbered]` 终章／附录树豁免 |
| `book.title` / `subtitle` / `description` | 每种语言一行：`zh = "…"`、`en = "…"` |
| `book.authors`、`license`、`isbn`（按语言）、`doi`、`date` | 进入版权页与 EPUB 元数据；`doi` 是出版 DOI，通常填写 Zenodo 概念 DOI。省略时会从根目录 `.zenodo.json`、`CITATION.cff` 或 README 中明确的 Zenodo DOI 链接自动读取 |
| `book.code` | 封面与站点卡片上的代号，形如 `GOLDEN//OBSERVE` |
| `numbering.unnumbered` | 不参与章节计数的主章路径与独立定理前缀，适用于终章等整棵章节树，见下文 |
| `outputs.html` / `pdf` / `epub` | 输出开关；`pdf = ["screen", "print"]`；可选加 `"academic"` 导出学术预印本版，省略配置或 `true` 仍只导出原两版 |
| `html.fold.enable` | HTML 侧栏目录是否可折叠，默认 `true`。设置为 `false` 时展开全部子页 |
| `html.fold.level` | HTML 侧栏默认展开几层，取 0 至 255 的整数，默认 `1`。设为 `0` 时只列各部标题与顶层条目。所有语言版本共用此设置，进入子页时自动展开当前路径 |
| `pdf.academic_paper` | 学术预印本开本，默认 `a4`；仅影响 `academic`，排印规范见 [PDF-TYPOGRAPHY.md](PDF-TYPOGRAPHY.md) |
| `pdf.academic_tags` | 预印本的可选 PDF 结构标签，默认 `false` 以控制文件体积；`true` 时保留结构标签 |
| `pdf.paper` | Typst 纸张名（`a4`、`a5`、`us-letter`、`iso-b5`…） |
| `epub.embed_fonts` | 是否嵌入标题与等宽字体 |

### 书库里有哪些书

`books/` 下每个含 `book.toml` 的目录是一本书，`site.toml` 的 `[books] order` 决定书库首页的顺序。`[books] hide` 列出要隐藏的书（glob 模式，按目录名匹配）：隐藏的书仍在 `books/` 中，可以随时看它的写法，但检查、钉版、构建、站点与发版都当它不存在，按名字点它（`--book`、`./tbook new-chapter` 等）会报错。要重新使用它，从 `hide` 中去掉该模式并运行 `./tbook pin --refresh`：隐藏期间运行的 `pin --refresh` 已把只被它引用的声明从锁文件中删去。从模板创建的书库设 `hide = ["example-*"]`，隐藏模板附带的示例书，而不是删除它们（删除会让以后合并模板改动时冲突，见 `docs/UPGRADING.md` §6）。`./tbook books` 列出可见的书，`./tbook books --hidden` 列出隐藏的书。规则详见 `docs/ARCHITECTURE.md` §2.1。

### `SUMMARY.md`

与 mdBook 相同：

```markdown
# Summary

[前言](README.md)              ← 前言类（无编号；其中的定理编号为 0.n）

- [第一章 …](ch01.md)          ← 编号章节（定理编号 1.n）
  - [1.1 …](ch01/section.md)   ← 嵌套小节（编号仍归第一章）
- [第二章 …](ch02.md)

[附录 A …](appendix-a.md)      ← 附录类（无编号；其中的定理编号为 A.n）
```

书末的“形式化验证账本”由构建自动追加，不要写进 SUMMARY。章节标题按行内 Markdown 读，转义与数学的显示规则见 §2（`[C\*-代数](ch03.md)` 显示为 C*-代数）。

### 终章不参与编号

需要保留终章的目录层级、同时让它和全部子页面退出章节计数时，在 `book.toml` 中配置：

```toml
[numbering.unnumbered]
"coda.md" = "Coda"
```

键是相对每个语言版本目录的主章路径，必须在各版 `SUMMARY.md` 的列表中恰好出现一次，且位于顶层；子页面自动继承。目录仍使用 `- [终章 …](coda.md)` 和缩进子列表。终章不占章号，之后的普通主章继续连续编号；原有前言的 `0.n` 与书末独立附录的 `A.n` 规则不变。值是独立的定理环境前缀，须以 ASCII 字母开头，只含字母、数字、下划线或连字符，且不与其他主章前缀重复；上例中终章及其子页共享 `Coda.1`、`Coda.2` 等计数。

HTML（包括启用 `[html] section-labels = true` 时的目录）、PDF 与 EPUB 使用同一模型。此配置不改写作者手写的标题编号：请同步移除各版 `SUMMARY.md`、正文标题与入口链接文字中的 `40.x` 等旧章号，并保留已发布的片段 id。不配置时沿用现有编号。

## 2. 环境

```markdown
::: {.theorem #thm-deficit-three-valued title="亏量只取三个值" lean="D5/S1/Deficit/DeficitThreeValued.deficit_three_valued"}
对所有自然数 $v_1, v_2$，
$$
c(v_1, v_2) \in \{-1, 0, 1\}.
$$
:::
```

| 种类 | 用途 | `lean` |
| --- | --- | --- |
| `theorem` `lemma` `proposition` `corollary` | Lean 验证或显式书面证明的结论 | 默认必须；`status="written-proof"` 时禁止 |
| `definition` | 定义 | 建议（指向 Lean `def`） |
| `conjecture` `problem` | 猜想、开放问题 | 禁止 |
| `example` `remark` | 例子、注记 | 可选 |
| `proof` | 证明思路（不编号；Lean 定理可选且宜简明，书面证明必填且须完整） | 可选 |

- 一个结论由多条 Lean 声明共同给出时：`lean="GID1 GID2"`。
- `title` 是一行行内 Markdown，可含行内数学：`title="$\beta$ 不保持加法"`。属性值里反斜杠与花括号原样保留；值里的双引号写 `\"`，`\\` 读作一个反斜杠（TeX 的 `\\` 要写成 `\\\\`）。
- 标题的显示规则（环境标题与 SUMMARY 中的章节标题相同）：`$…$` 内是 TeX，原样保留；`$…$` 外，反斜杠加 ASCII 标点是 Markdown 转义，各端（HTML 页头、侧栏、页面 `<title>`、站点目录、PDF、EPUB、账本）都只显示标点本身：`C\*-代数` 显示为 C*-代数，`snake\_case` 显示为 snake_case，`\$5` 显示为 $5 且不会成为公式。除行内数学与 `[@id]` 外，不要在标题里用强调、行内代码等格式：HTML 页头、侧栏与站点把它们当作纯文字，PDF/EPUB 却会排版，两端不一致。
- `title` 中可以引用别的条目：`title="[@thm-deficit-three-valued] 的推广"` 显示为“定理1.3 的推广”（PDF/EPUB 中带链接）。id 不存在时 `./tbook check` 报错。
- 环境可以嵌套（例如 `remark` 里放 `example`），但不要把 `proof` 放进定理内部——写在定理之后。对 `lean="<GID>"` 定理，完整推导已由 Lean 内核检查，`proof` 块可选或仅写数句直觉骨架加固定结语，不必抄录长段机械形式化步骤；是否保留该 `proof` 块须在所有语言版本保持一致。

### 源文有书面证明，尚无匹配的 Lean 声明

书面证明与开放问题是两种状态。必须先搜索冻结库；已有陈述匹配的 Lean 验证时引用 Lean。只有尚无匹配验证且源文已有证明时，才可使用书面证明状态；有 DOI 时填写 DOI，没有 DOI 的新论文填写源论文仓库地址。以下为语法示意，来源、定位和 issue 必须替换为真实信息：

```markdown
::: {.theorem #thm-written status="written-proof" proof="pf-written" doi="<裸 DOI>" source="Theorem 2.1" request="https://github.com/the-omega-institute/trureturing-requests/issues/<编号>" title="源文结果"}
忠实转述源文的陈述，并给出来源与适用范围。
:::

::: {.proof #pf-written}
源文的书面论证，或忠实、完整的解释；注明出处。
:::
```

`status="written-proof"` 只用于 `theorem/lemma/proposition/corollary`，不能同时有
`lean`（空值也不行）。`proof="id"` 必须指向同一语言版本里非空的 `proof` 块，
可跨章节。`doi` 与 `repository` 至少填一个；`doi` 必须是一个裸 DOI（`10.<注册者>/<后缀>`，不填 URL），没有 DOI 时用 `repository="https://…"` 指向源论文仓库。`source` 是源文定理编号或章节页码，`request` 是共享请求仓库的 issue URL。各语言的状态、proof id、DOI/仓库、原文定位和 issue 必须相同，且每版都要有论证；注释或代码围栏
不算书面证明内容。工具只检查结构，证明是否正确、完整、忠实于来源由作者与评审负责。

所有输出显示紫色 **书面证明 / WRITTEN PROOF**，徽章不带链接，不计入 `LEAN ✓ n`；
账本单列，并链接书内证明、DOI 或源论文仓库和形式化请求。Slidev 必须用 `<TheoremCard status="written-proof" cite="thm-written" doi="…" source="…" request="…" …>`；没有 DOI 时省略 `doi` 并填写 `repository="https://…"`，来源字段与书中一致，不得给 `gid`；不能用独立 LeanBadge 代替有关联证明的定理卡。Beamer 的 `bookresult` 自动继承书中的状态和来源。开放问题仍用 conjecture/problem。

先搜索并复用已有形式化请求；没有匹配项才新建。在 issue 正文或评论登记本书引用，标题、登记标记和去重规则见 [形式化请求规范](FORMALIZATION-REQUESTS.md)。`./tbook check` 核对 issue 存在、标题和登记；`--offline` 对未联网核验给出警告。DOI 是否真实、是否支持这条陈述，以及是否已有匹配 Lean 验证，须由作者与评审核对；语法校验不能替代这一步。
未经证实却遗漏状态的形式结论仍报错并显示 UNVERIFIED。

这里不提供“最近 Lean 声明”的环境属性：特例或变体不能作为本结果的验证引用。
如需比较，在正文明确说明关系与差异，使用普通来源链接；不得给书面证明结果添加
`lean` 或绿色徽章。模板层可在独立的比较记录中保存特例/变体关系，用于后续形式化。

### 选择正确的 GID

1. 在 trureturing 中找到声明所在文件 `D5/…/Module.lean`，模块路径就是 `D5/…/Module`。
2. 声明名写完整 Lean 名或其唯一后缀：`deficit_three_valued` 或 `Deficit.deficit_three_valued`。模块的命名空间不一定等于模块路径（如 `DeficitThreeValued.lean` 的命名空间是 `D5.S1.Deficit`），后缀匹配会处理这一点。`of_ρ_eq_self`、`mk₂`、`isSome?` 这样的名字照原样写；不是 Lean 标识符的分量写成 `«…»`。
3. 确认 `Golden/Frozen/state/D5/…/Module.lean.json` 存在。不存在 → 模块未冻结，不能引用。
4. 新增 GID 后运行 `./tbook pin --refresh`。

## 3. 数学

- 行内 `$…$`；开头的 `$` 后不能是空格，结尾的 `$` 前不能是空格、后面不能紧跟数字（所以“价格 $5”不会被当作公式）。
- 块级 `$$` 各占一行，前后空行；多行推导用 `aligned`。
- 跨行的公式（`$$` 与 `$$` 之间，或跨行的 `$…$`）整个属于所在段落：其中以 `+`、`-`、`>`、`#`、`=` 或四个空格开头的行都不开始列表、块引用、标题或代码块（Pandoc 先读公式，HTML 端在 mdBook 之前渲染公式，工具也照此判断）。公式中不能有空行（块引用里也不能有只含 `>` 的行），也不能含行内代码、HTML 注释或 HTML 标签，否则不配对，按普通文字处理（`$$` 不配对时构建给出警告）。
- 公式也不跨过开始围栏代码块的行（在所在段落的列表项、块引用中缩进不超过三格的 ```` ``` ```` 或 `~~~`）：代码块上方没有配对的 `$`（如“把 bin 目录加入 $PATH：”下面紧接一段含 `export PATH=$HOME` 的代码）不会把代码吞进公式，HTML 照常显示代码块。Pandoc 却先读公式：这个 `$` 之后的第一个 `$`（`$$` 则是第一个 `$$`）在代码块里或其后、中间没有空行时（对 `$` 还要求它前面不是空白、后面不是数字），Pandoc 把两者之间连同围栏读成一个公式，PDF/EPUB 因此与 HTML 不同，`./tbook check` 给出警告并指出这个 `$` 所在的行与列：把它写成 `\$`。
- 不用 `\(`、`\)`、`\[`、`\]`。
- 字面美元号写 `\$`。
- 章节标题、`SUMMARY.md` 的链接标题与部分标题、书名都可写 `$…$`：HTML 构建时预渲染为 KaTeX，侧栏目录也保留公式排版；浏览器标签与搜索索引用公式的可见文字。例：`- [关于 $\beta_1$ 的估计](estimates.md)`，正文对应 `# 关于 $\beta_1$ 的估计`。
- 预设宏（`\norm`、`\floor`、`\ceil`、`\Tr`、`\tr`、`\diag`、`\ketbra`、`\dyad`、`\vv`、`\nicefrac` 等）只在 `tools/tbook/mathrender.py` 的 `TEX_MACROS` 中定义：HTML 端交给 KaTeX，PDF/EPUB 端由 Pandoc 作为 `\newcommand` 展开，三端渲染一致（环境标题中也可用）。其他宏请写成标准 LaTeX 数学命令。
- `\|` 是范数竖线，表格单元格里也一样；绝对值写 `|x|`。

## 4. 引用与链接

每本书选用一种标准引注体例，如 Chicago 著者—年份制或 GB/T 7714，同一作品各语言版沿用同一体例。在论断旁标出引文，在脚注或参考文献中给出足以找回原作的书目信息。书中可链接 trureturing-requests 中对应的形式化请求，说明陈述的形式化进展。数学依据另引原始文献、书内证明或冻结声明。禁止在正文、附录、脚注、图注与参考文献中引用普通 Issue、讨论评论或 PR，即使链接文字写成「证明」或「计算」也一样。修订遇到此类链接时，追到实际支持该断言的来源。若推导只见于讨论帖，应在书中给出可核查的论证并注明贡献者，或待有可引用的原始来源后再采用。

### 按引用对象选写法

| 读者要查什么 | 正文写法 |
| --- | --- |
| 书内编号条目 | 写 `[@thm-deficit-three-valued]`。构建按本语言生成种类、编号和跳转。需要提醒读者内容时，把定理名称放在引用旁。 |
| 章、节或图 | 章节用相对路径，指向具体一节时加该节的稳定片段。静态图用 `.figure`，实验卡用带 `preset` 的 `.viz`，影片与报告用 `.film`、`.slides`。在讨论图中细节的句子旁嵌入相应对象，写法见第 5 节。 |
| 本书采用的冻结声明 | 定理环境用 `lean="<GID>"` 声明证据，正文直接讨论源码时用 `[声明名](lean:<GID>)`。两者由本次构建的锁解析。复述书中已给出的定理用书内条目 id。 |
| 论文、专著或预印本 | 首次给出足以辨认作品的作者、题名和出版年或版本。在引用具体结论的句子旁给出定理、式、节或页码。期刊版优先链接 DOI，引用特定预印本的编号时链接实际核对的 arXiv 版本。专著的页码应对应所列版次。 |
| 外部形式化工程、程序或数据 | 署名并链接支持该句的版本。引用代码用含完整提交 SHA 的文件链接和声明名，引用数据用发布版本或版本 DOI。若声称有独立重放，另引相应的核验记录并交代覆盖的命题。 |
| 本书本身 | 引用整部作品可用出版概念 DOI。引用某版的页码、图或原句时给出该版的版本 DOI 或 Release、语言与定位。 |

例如，采用著者—年份制时，正文写「由 Haah（2019，定理 2）可得……」。对应书目为 Haah, Jeongwan. 2019. “Product Decomposition of Periodic Functions in Quantum Signal Processing.” *Quantum* 3: 190. [10.22331/q-2019-10-07-190](https://doi.org/10.22331/q-2019-10-07-190)。正文可将题名或原文定位作为链接文字。单列标识符时，DOI 显示为裸号并链接到 `https://doi.org/<DOI>`，arXiv 显示为 `arXiv:<编号或版本号>`。书面证明环境的 `doi` 属性填写裸号，`source` 填原文定位，`request` 链接形式化需求，完整证据要求见第 2 节。没有 DOI 的普通文献可链接出版社、作者存档或稳定的源文。

引文紧跟所支持的断言。书目较长时可放在本章脚注，或在章末列出并从引用处链接。后文按所选体例复引，并保留此次用到的具体定位。翻译时保留同一作品、版本、声明和定位，只翻译叙述与链接说明。原作、镜像、核验回执各说明自己的用途。外部资料的证明状态写入正文，绿色徽章仅由本书冻结声明生成。

外部定理作为论证输入时，首次使用注明证明者、所用结论和可复查的来源，后文直接写「由该定理」或陈述所得推论。例如，Levent Alpöge 在 Lean 中证明了经典 Riemann 猜想，故 $\zeta$ 的非平凡零点实部均为 $1/2$。保留结论的历史名称、书内定理环境的证据要求，以及推导所需的其他独立条件。相关变体和更强命题按各自的证据表述。见 [Lean 声明 `riemannHypothesis : RiemannHypothesis`](https://github.com/leanprover-community/riemann-hypothesis/blob/56213504fa5f5b758a85fd6d8aa19df1db58ce1b/src/Main.lean#L9)和 [Lean FRO 与 Mathlib Initiative 的联合核验说明](https://leanprover-community.github.io/blog/posts/riemann-hypothesis/)。 若书库所钉提交已收录该定理，定理环境引用对应 GID。经典 RH 的 GID 为 `D5/S3/Zeros/GRH.riemannHypothesis`。[D5 冻结记录](https://github.com/the-omega-institute/trureturing/blob/51b3225a38a341ff6436cd5f8851868f0d52d311/Golden/Frozen/state/D5/S3/Zeros/GRH.lean.json)

### 链接与脚注语法

| 写法 | 结果 |
| --- | --- |
| `[@thm-deficit-three-valued]` | “定理1.3”，链接到该定理（跨章节可用） |
| ``[`deficit_three_valued`](lean:D5/S1/Deficit/DeficitThreeValued.deficit_three_valued)`` | 指向所钉提交上 Lean 源文件对应行的永久链接 |
| `[该定理][lt]` + `[lt]: lean:D5/…/Module.name` | 引用式写法，同上；尖括号 `(<lean:…>)` 与自动链接 `<lean:…>`（显示为 GID）也可以。各种写法见表下说明 |
| `[第二章](ch02-refutation-observation.md)` | 章节链接（HTML 为页面链接，PDF/EPUB 为内部跳转） |
| `[观测能恢复什么](ch02-refutation-observation.md#观测能恢复什么)` | 章节内标题：片段按目标章节内的标题解析（与 HTML 相同），各章都有的同名标题（如“小结”）不会串章；片段照抄 HTML 页面上的锚点即可，标题含公式或脚注时也一样（`## 关于 $\beta$ 的估计` 的片段是 `#关于-β-的估计`；`## 注释[^a]` 的片段是 `#注释1`，数字是该脚注在本章的编号；标题里的 HTML 注释不进锚点）。片段也可以是目标章节里的显式 id（`{#id}`）或任一环境 id。目标章节没有的片段，HTML 中只打开该页，PDF/EPUB 中只显示链接文字并警告，不会落到别章的同名锚点上 |
| `![图注](../assets/figure.svg)` | 图片；放在 `assets/` 的图各语言共享 |
| `![图注][fig]` + `[fig]: ../assets/figure.svg` | 引用式图片，同上 |
| `![图注](<../assets/有 空格.svg>)` | 路径含空格时用尖括号 |
| `[数据表](../assets/data.csv)` | 文件下载：HTML 指向复制进 `_book/` 的文件；PDF/EPUB 不能内嵌非图片文件，改为指向网站上的同一文件（需要 `site.toml` 的 `base_url` 或可推断的 repo，否则只保留文字并警告） |

脚注 `[^1]` 在每章内独立（PDF/EPUB 合并全书时自动加章节前缀）。定义 `[^1]: …` 也可以写在块引用或列表项里（`> [^1]: …`、`- [^1]: …`），或紧贴在正文行下面（缩进不到四格），各端都把它当作本章的脚注。下面这些位置的 `[^1]` 在 HTML 端（mdBook）不是脚注引用；PDF/EPUB 合并时也不给它们加前缀，所以同样不指向本章的脚注；标题锚点里的脚注编号也不计它们：转义的 `\[^1]`；代码、HTML 注释与公式里的；原始 HTML（HTML 块、标签的属性）、自动链接、链接地址与链接标题里的；环境标题里的；紧接 `(…)` 或 `[x]` 的（mdBook 把 `某定理[^1](1972)` 读成链接；`[ ]` 这样只有空白的方括号不算）。HTML 块随所在的块引用或列表项结束：块引用里的 HTML 块后紧接一行不带 `>` 的文字，或列表项里的 HTML 块后紧接一行缩进不到该项内容的文字，这一行已不在 HTML 块中，其中的 `[^1]` 照常是脚注。

两端读法不同的脚注写法，`./tbook check` 给出警告：

- 引用与定义的标签只差大小写（`[^A]` 对 `[^a]:`）：HTML 显示一个链不到注文的编号，PDF/EPUB 显示文字 `[^A]`。标签照定义写。
- `[^1]` 紧接 `(…)` 或 `[x]`：HTML 是链接（`[x]` 不是链接引用时是文字），PDF/EPUB 是原文，都不是脚注。`(` 前加空格或反斜杠，`[` 前加空格。
- 标签含空格或 `^`（`[^a b]`）：mdBook 当作脚注，Pandoc 当作链接。换一个不含它们的标签。

`@` 只在 `[@id]` 中表示引用，正文里的 `@name` 是普通文字。

正文加粗用 `**…**`，标记内侧不要留空格。中文可写 `这是**术语（term）**的说明`、`这是**“重点”**后文`，也可在加粗中使用行内公式；构建会处理 mdBook 的中英文标点边界，使 HTML 与 PDF/EPUB 一致，无须在汉字之间补空格。代码和转义后的 `\*\*` 按原样显示。

代码块里的内容各端都照原样显示，其中的脚注、链接、图片、`[@id]`、`lean:` 链接与公式都不改写、不检查。代码块有两种：围栏代码块（```` ``` ```` 或 `~~~`），与缩进代码块。缩进代码块是比所在位置的内容再缩进四格（一个制表符算四格）的行，所在位置可以是顶层、列表项、块引用、脚注或定义（`:` 开头的行）的正文；列表项的内容从标记后的第一个字算起，所以 `1. 运行：` 下的代码缩进七格，`- 步骤` 下缩进六格，只与内容对齐的缩进行是该项的下一段；脚注的正文缩进四格，其中的代码缩进八格。缩进行紧接在段落行下面时仍属于该段落，代码块前要空一行。

围栏代码块以同一种字符、不短于开头的围栏结束；在列表项、块引用、脚注或定义中，代码块的各行与结束围栏都要与开头的围栏同样缩进（块引用中每行都带 `>`）。遇到缩进不足或不在块引用中的行时，mdBook 在这里结束代码块（这一行若是围栏，又开始一个新的代码块），Pandoc 却另有读法：可能把这一行当作结束围栏，也可能根本不当作代码块。从未闭合的围栏，mdBook 把其后全文显示为代码，Pandoc 不当作代码块。两种情况各端显示不同，`./tbook check` 都给出警告；工具按 mdBook 的读法处理，因此其后被当作代码的部分不再检查。

定义（`:` 开头的行，其正文同列表项）跟在术语之后：术语是同一位置（顶层、列表项、块引用等）只有一行的段落，紧挨着定义或隔一个空行；同一术语的下一条定义同样以 `:` 开头，与上一条定义之间可以隔任意空行。术语多于一行、术语与定义之间隔了不止一个空行时，mdBook 仍读作定义而 Pandoc 不读作定义；`~` 开头的定义只有 Pandoc 认。这些情况 `./tbook check` 给出警告，工具按 Pandoc 的读法处理。只有一个 `:` 的行也开始定义，正文从下一行写起，从冒号后一列算缩进（所以下一段缩进四格是段落，五格才是代码）；冒号行与正文之间不要空行：mdBook 在空行处结束定义，Pandoc 不结束，`./tbook check` 给出警告。不是定义而行首要写冒号时，写成 `\:`。

引用式链接定义（`[fig]: ../assets/x.svg "标题"`）必须独占一行（也可以在列表项或块引用里），地址后只能跟可选的标题：`"…"`、`'…'` 或 `(…)`，其中可用反斜杠转义（`"Knuth 的 \"进位\" 图"`），与 CommonMark 相同；`[注]: 原图见 [fig](../assets/x.svg)`、`[1]: Knuth, TAOCP.` 这样后接正文的行是普通段落，在列表项（`- [1]: Knuth, TAOCP.`）、块引用或列表的续行里也一样，各端都显示，其中的链接照常处理；`[3]: <lean:…>，引用中` 也是段落（`<…>` 后紧接文字；不带尖括号的地址不能以 `<` 开头），`<lean:…>` 是自动链接。定义不能打断段落：它只能是段落的第一行，或紧接在段落开头的另一条定义之后（标题跨行的定义也算）；接在段落文字下一行的 `[fig]: ../assets/x.svg` 不论缩进多少都是段落文字，各端照原样显示，其中的地址不改写、不检查。冒号后什么也没有的 `[x]:`，只有下一行是地址（可带标题）时才是定义；下一行是空行、标题或普通文字，或者没有下一行时，它也是普通段落，各端都显示为文字。下一行是地址时，mdBook 与 Pandoc 都把这两行读作定义、都不显示（“下一行”是一个词也算地址），但工具不读写在下一行的地址：不检查、不复制文件，PDF/EPUB 也不解析它（链接断开，EPUB 可能构建失败），所以 `./tbook check` 对带协议（`https:` 等）以外的这种地址给出警告：把地址写在标签那一行；这两行本是正文时，把标签的 `[` 写成 `\[`。

地址为空的链接与图片（`[文字]()`、`![图]()`、`[x]: <>`）各端都能构建，但显示不同：HTML 中链接指向本页、图片是破图，PDF/EPUB 只显示链接文字或图片说明。`./tbook check` 对写在一行内的这几种给出警告。

`lean:` 链接可以用 CommonMark 的任何单行写法：行内或尖括号地址、带 `"…"`、`'…'` 或 `(…)` 标题、链接文字里有成对的方括号（`[x [y] z](lean:…)`）、链接里套图片、自动链接 `<lean:…>`，或引用式定义（也可以在列表项或块引用里）。每种写法的 GID 都由 `./tbook check` 核对、由 `./tbook pin --refresh` 收录。链接必须写在一行内：链接文字、地址或标题跨行，定义的标签跨行或地址写在下一行，以及原始 HTML 里的 `lean:` 地址，工具都读不到，`./tbook check` 报错；地址写成 `<lean:…>` 时也一样（链接文字跨行而地址是 `(<lean:…>)`，或 `[x]:` 的下一行是 `<lean:…>`）：它是这个链接或定义的地址，不是自动链接（不是定义时仍是自动链接，照常核对：`[1]: <lean:…> 文字` 地址后跟正文，或 `[x]:` 是段落的续行）；构建时去掉这样的 `lean:` 地址（链接只留文字，定义与 HTML 属性的地址写成 `#`），任何输出都没有 `lean:` 地址。环境标题里不能放 `lean:` 链接：`./tbook check` 报错，各端只显示链接文字。

HTML 注释 `<!-- … -->` 不出现在任何输出中：其中的图片、链接、`[@id]`、`lean:` 链接与环境都不改写、不检查、不编号，适合放待补的图。注释有两种：

- 注释块：以 `<!--` 开头（最多缩进三格；在列表项等容器中从其内容算起）且本行没有 `-->` 的行，到含 `-->` 的那一行为止。这一整行都按注释处理，所以 `-->` 后面不要接正文（mdBook 会把它当作原始 HTML 原样输出，其中的链接与 `[@id]` 既不改写也不检查）。没有 `-->` 时 `./tbook check` 报错。
- 行内注释：其他位置的 `<!--`，到 `-->` 为止，可以跨行，但只在同一段落内；表格的每一行各算一个段落。段落在 `-->` 之前结束（空行、标题、新的列表项、代码块、表格的下一行等）时，这个 `<!--` 只是普通文字，HTML 照原样显示；Pandoc 却会一直隐藏到后文的下一个 `-->`，PDF/EPUB 因此与 HTML 不一致，所以后文还有 `-->` 时 `./tbook check` 给出警告。

缩进代码块与行内代码里的 `<!--` 是代码，不开始注释。

当前出版的版本只写在锁文件。正文使用 `[{commit}](trureturing:)` 显示完整提交并链接该提交；审计表使用 `[{source}](lean:GID)` 显示文件与当前行号、`[{statement_id}](lean:GID)` 显示 `sha256:` 后八位摘要前缀。这三个保留标签只用于单行行内链接（不要包进代码、图片、环境标题或引用式定义），HTML/PDF/EPUB 共用同一解析器；普通 `lean:` 链接不变。真实历史比较继续用字面的历史提交与元数据，不把它们换成当前引用。

## 5. 媒体

```markdown
::: {.viz src="golden-carry" height="560"}
图注：拖动滑块观察进位。
:::

::: {.viz src="my-viz" preset="half" height="500"}
**一句标题。** 引用可视化的一张实验卡：图贴在讲到它的那句话旁边。
:::

::: {.film src="golden-deficit"}
:::

::: {.slides src="overview"}
:::

::: {.figure src="phase-square"}
**相位正方形。** 青色三角形中亏量为 $+1$，品红三角形中为 $-1$。
:::
```

静态图用 `::: {.figure src="<图名>"}` 引用，图名对应脚本 `books/<slug>/figures/<图名>.py`：一张图只讲一件事，放在讲到它的那句话旁，各语言版本位置与 `src` 相同，只翻译图注。图由脚本生成（`./tbook fig new|build|shots`），每种语言一版标签；HTML 中随深浅主题变化，PDF 的屏幕版与印刷版各用自己的配色。图注必须有，且不能只是编号。标准、画图库的用法与看图的方法见 `skills/book-figure`。图片语法 `![图注](../assets/x.png)` 只用于照片、截图这类不能由脚本画的图片，图注同样不能只是编号；用图片语法引用 `assets/` 里写死颜色的 SVG（没有角色类、没有 `prefers-color-scheme`），或让两种语言共用一个带字的 SVG，`./tbook check` 都给出警告。图在手机上（正文栏宽 358 px，按 `min(1, 358 / 宽度)` 缩小，分栏图按最宽一栏）最小的标签不得小于 10 px，低于时 `./tbook fig build` 与 `./tbook check` 警告，`site.toml` 的 `[figures]` `phone_labels = "error"` 可升为错误。媒体块（`.figure`、`.viz`、`.film`、`.slides`）放在各自对应的那句话之后，相邻两块之间要隔着正文：两块只隔着空行或 HTML 注释相邻时，`./tbook check` 对这一对给出警告（两块的种类、`src`、实验卡的 `preset` 与行号）。不带 `preset` 的完整实验室紧跟同一页面的最后一张卡最常见：把实验室挪到章末最后一段之后，或在两者之间用一句正文交代。

外部资源：`src="trureturing-visualize:<id>"`、`src="trureturing-film:film-001-v1"`。HTML 中为交互嵌入或播放器；PDF/EPUB 中为缩略图/海报加在线地址。媒体块在各语言版本中也必须一一对应。

可视化的每张实验卡都可以单独引用：`preset="<卡>"`（页面里的 `data-preset`）。HTML 中它是一张不带内部滚动的图，开在那张卡上，“全屏打开”进入同一状态的完整实验室；PDF/EPUB 中它是那张卡的带标签静态图 `viz/<id>/fig-<卡>.<语言>.jpg`（`node tools/node/viz-thumbs.mjs <book> <id>` 生成，本地使用、不提交）。把图放在讲到它的那句话旁边，图注用与图例相同的颜色词和符号；不带 `preset` 的嵌入是完整实验室，通常每个可视化在章末放一处。各语言版本引用的卡必须相同，`./tbook check` 会核对卡存在、版本一致、静态图齐全。设计与制作见 `skills/book-viz`。

视频目录直接使用具体片名的 kebab-case 写法，例如 `golden-deficit`。`film.json` 只填写双语标题等内容元数据，不另填视频 ID 或所属章节；正文引用 `::: {.film src="golden-deficit"}`，各端显示片名，不显示视频编号。

本书的视频是构建产物：`./tbook build films|site|all` 渲染（输入未变时从缓存恢复），站点托管在 `<slug>/films/<name>/`。章节中的播放器播放 720p 旁白版、附 `film.json` 的 `outputs` 所列视频的下载链接（默认只构建 720p 旁白版与封面，1080p 与纯配乐版本列出才构建）；站点没有该视频时（缺少视频工具链且缓存未命中）显示海报与“视频未构建”。PDF/EPUB 显示提交的 `poster.jpg`，有 `base_url` 时加视频页地址。编写与构建见 `skills/book-film`。

## 6. 多语言流程

1. 在权威版本（默认中文）中写作、通过 `./tbook check`。
2. 把改动同步到其他语言：相同的文件、相同的环境顺序、相同的 `#id` 与 `lean`。只有正文、标题、图注是翻译的。
3. 再次 `./tbook check`：任何不一致都会报出“item N differs between editions”。
4. 英文要自然、准确。理论术语以 trureturing 的英文名称为准（Lean 声明名、Blueprint 标题）。

## 7. 诚实标注

- 只有 `LEAN ✓` 表示 Lean 内核验证；书面已证结果必须明确其 DOI 或源论文仓库、证明责任和形式化请求，不得称为 Lean 已验证。
- 构建只在锁文件确认每条 GID 都是已冻结的 Lean 定理时显示 `LEAN ✓`；否则显示红色 `UNVERIFIED`（徽章在各端都不是链接），也不计入“LEAN ✓ n”等统计（`./tbook check` 会报错，不能发布）。页脚与账本只给锁文件解析了的声明链接（例如误引的 Lean 定义，链接到它的源码），锁文件没有的 GID 显示为不带链接的文字。
- 不把存在性写成可构造，不把一个反例写成最小反例，不把示意图的数值写成实验或模拟结果。
- 引用尚未形式化的文献结果时，可保留注明来源与边界的 `remark`；若要使用定理类环境和书面证明徽章，必须满足本节的 DOI 或源论文仓库、证明和请求登记要求，不要把已证结果误写成开放问题。

## 8. `./tbook check` 常见报错

| 报错 | 处理 |
| --- | --- |
| `theorem #… cites no Lean declaration` | 加 `lean="…"`；若未证明，改为 `conjecture` |
| `… is not in trureturing.lock.json` | `./tbook pin --refresh` |
| `module … is not frozen at …` | 该模块在所钉提交上没有状态片：换一个已冻结的声明，或先在 trureturing 中完成冻结，再 `./tbook pin` |
| `no frozen declaration named …` / `ambiguous` | 检查名字；歧义时写更长的后缀 |
| `is a Lean def, but theorem-like environments must cite theorems` | 定义请用 `definition` 环境 |
| `item N differs between editions` | 对齐各语言版本的环境序列 |
| `[@x] refers to no environment` | 检查 id 拼写；id 只在同一语言版本内解析（正文与环境标题中的 `[@x]` 都会检查） |
| `cannot parse this fenced div opening line` | 检查 `::: {…}` 中的引号是否成对；值内的 `"` 写成 `\"` |
| `HTML comment is never closed` | 给以 `<!--` 开头的注释补上 `-->`；否则其后的全部内容都算作注释 |
| `'<!--' … is not closed in its paragraph`（警告） | 在同一段落内补上 `-->`；要显示字面的 `<!--`，写成行内代码 `` `<!--` `` |
| `the fenced code block opened on line … ends at this line without a closing fence`（警告） | 把代码块的各行与结束围栏缩进到与开头的围栏相同（见 §4） |
| `fenced code block is never closed`（警告） | 补上结束围栏 |
| `mdBook (HTML) reads this ':' line as a definition …`（警告） | 术语写成一行，与定义之间至多隔一个空行；不是定义时行首写 `\:` |
| `'~' starts a definition for Pandoc …`（警告） | 定义改用 `:` 开头 |
| `this definition's ':' line holds nothing and a blank line follows it …`（警告） | 去掉冒号行后的空行，或把定义的第一行写在冒号后（见 §4） |
| `the '$' at column … is not closed before the fenced code block on line …`（警告） | 字面美元号写 `\$`（见 §3） |
| `'…' is the destination of the reference definition whose label ends the line before …`（警告） | 把地址写在 `[x]:` 那一行；两行本是正文时写 `\[x]:`（见 §4） |
| `pinned commit … is not on branch 'dev'` | 所钉提交未合入 `site.toml` 的 trureturing 分支（默认 `dev`）：改钉该分支上的提交（`./tbook pin`） |
| `could not verify that pinned commit …` | 设置 `TRURETURING_DIR` 指向含该提交的 checkout（必要时先 `git fetch`），或联网让 GitHub API 回答（设置 `GITHUB_TOKEN` 可免匿名限额）；GitHub Actions 中这是错误 |
| `not listed in SUMMARY.md` | 加入 SUMMARY 或删除文件 |
| `figure … has no caption` / `has a placeholder caption` | 给 `.figure` 块或图片写一句说明这张图的图注；“图 13”这样的编号不算图注 |
| `… is stale: its script draws something else` / `has not been generated` | `./tbook fig build --book <slug>`，生成本地 `figures/*.svg`，只提交脚本 |
| `figure …: its smallest label (…) is … px on a phone, below 10 px`（警告，`site.toml` 可升为错误） | 做窄、分栏（`WRAP = True`）或加大最小字号，提示里给了具体数值（见 `skills/book-figure`） |
| `… is a hand-drawn SVG with its colours written in`（警告） | 改写成图脚本 `figures/<name>.py`，用 `::: {.figure}` 引用；图片语法只留给照片一类 |
| `… has text and is shown by the zh, en editions alike`（警告） | 每种语言一版标签：改成图脚本，或各语言各用一个文件 |
| `… and … sit next to each other with no text between them`（警告） | 把两块各自挪到对应的那句话之后，块与块之间有正文；完整实验室挪到章末最后一段之后 |
| `no figure books/<slug>/figures/<name>.py` | `.figure` 的 `src` 没有对应脚本：核对图名，或 `./tbook fig new <slug> <name>` |
| `no chapter, deck, film or visualization of this book uses this file`（警告） | `assets/` 里的遗留文件：删除，或在章节里引用 |

## 9. 学术报告（Beamer）

传统学术报告用 `./tbook slides new <book> <deck> "<title>" --academic --editions en`。`deck.toml` 声明 `kind="academic"`、所选 `editions`、`aspect="4:3"`（或 `16:9`）、`structure_colour`、短作者/标题，可选 `institution`、`coauthors`（原主题显示 Joint work with …）、`date`、`navigation_symbols=true`（默认隐藏导航按钮），以及自有 `theme_dir`/`theme_name` 与 `institution_graphic`。每个所选语言给一个标题；所选第一语言是 `slides.tex`，其他为 `slides.<lang>.tex`。可以只覆盖书的一部分语言；同一 deck 内逐帧对齐。现有 Slidev deck 的格式不变。

TeX 源在导言区写 `\input{tbook-deck}`；用 `\begin{bookresult}{thm-…}` 引用书中 id，正文自己写，种类、编号、标题与 Lean 徽章由书和锁生成。开放问题没有 GID；未解析的 GID 显示 `UNVERIFIED` 并使检查失败。`\PinnedCommit` 显示当前钉版，`\FormalVerification` 生成本报告引用过的结果账本。按“标题页、提纲、section/subsection/frame、appendix”组织，逐帧写 `% Manuscript: ...`，用 `\note{...}` 保留演讲备注。

`\BookViz{golden-carry}{plus}` 插入纸面静态图并链接在线实验；先用 `./tbook slides snapshots <book>` 生成并提交 `fig-<卡>.<语言>.paper.png`。`\BookFigure{phase-square}` 经现有 `figure.materialize(...,"paper")` 路径插图，检查会拒绝过期 SVG。章节仍用 `::: {.slides src="<deck>"}`，各语言媒体序列一致；deck 缺少该语言时链接所选第一语言。完整命令、源解析边界、自有主题与排版规范见 [theme/beamer/README.md](../theme/beamer/README.md) 和 `skills/book-slides`。

## 统计与派生产物

全书统计作为编译产物按需生成，源码只保存选择与引用。删除手工维护的总数、排名、声明表、地图数据与图片副本，避免增删章节或钉版时修改同一批统计文件；逐条数学证据仍在正文维护。下游自由选择需要的视图与展示方式，不默认向每本书追加统计页面。

### 在正文直接引用

```markdown
::: {.stats src="summary"}
:::

下面的索引在构建时生成，逐条核对仍应回到正文的假设与结论。

::: {.stats src="declarations" display="link" group="theorems" format="html"}
查看定理声明索引
:::
```

`display="embed"`（默认）把生成的 Markdown 表格嵌入 HTML、PDF 与 EPUB；`display="link"` 链接独立产物，`format` 可选 `html`（默认）、`markdown`、`csv` 或 `json`。Markdown 下载保留为纯文本资源，避免被 mdBook 当作章节链接。PDF/EPUB 中的产物链接指向站点所发布的副本。没有统计块的书不会生成这些视图。

| `src` | 内容与口径 |
| --- | --- |
| `summary` | 唯一声明数与各类证据环境的简表 |
| `evidence` | Lean 已验证、书面证明、开放条目与定义环境分别计数 |
| `environments` | 各类环境的出现次数 |
| `kinds` | 按 Lean 声明种类统计唯一声明 |
| `chapters` | 子页面归入主章后的引用统计 |
| `pages` | 每个出版源页面的引用统计 |
| `declarations` | 带冻结源码链接的声明索引 |
| `reuse` | 按引用源文件数与引用位置数排序的声明复用表 |

引用按源位置去重，同一行重复链接不额外增加位置数。

`declarations` 与 `reuse` 可用 `group="all|theorems|definitions|inline"` 选择分区。`theorems`、`definitions` 是环境引用的声明分区；`inline` 是没有环境引用的其余声明，不是证明等级。大索引可选择独立链接，正文只嵌入需要的简表。中英文统计块的视图、显示方式、格式与分区须逐项对齐，说明文字自然翻译。统计块不计为定理，不接受 `lean` 或其他证据属性；生成结果不回流为计数输入。

### 导出或供其他消费者使用

```bash
./tbook stats --book example-monograph          # 只显示紧凑摘要
./tbook stats --book example-monograph --write  # build/statistics/example-monograph.json
./tbook stats --book example-monograph --json   # 标准输出完整明细
./tbook stats --book example-monograph --write --view summary --view kinds --format markdown --format csv --lang zh --lang en
./tbook stats --book example-monograph --write --view declarations --group theorems --format html
```

`--view`、`--format` 与 `--lang` 都可重复选择；指定视图而未指定格式时默认 Markdown。完整原始快照保存在 `build/statistics/<book>.json`，选定视图保存在 `build/statistics/<book>/<view>[.<group>].<lang>.<ext>`。这些文件均被 Git 忽略，内容未变时不重写。正文引用的产物由构建自动暂存和发布，不需要先手工运行统计命令。

自定义静态图、交互页面、幻灯片或外部分析程序可以读取 JSON/CSV 编译产物；发布时按需作为附件或站点资源提供，不复制总数或整份数据到受版本管理的程序。不要维护会随统计重排的声明序号。

环境次数、唯一声明数和跨章复用是不同的量；书面证明、开放问题、定义均不计入 `lean_verified`。“全书统计”与“证据概览”在 Lean 验证总数下列出无公理、依赖公理与公理依赖未知的环境次数，原始快照的 `lean_axioms` 也记录这三个计数。一个定理框引用多条声明时，全部明确无公理才计为无公理，有一条记录了所用公理便计为依赖公理，其余计为未知。只统计目录中的权威版本，忽略代码示例与未出版文件；声明仅限本书的正文及媒体引用，其他书的锁定声明不增加本书总数。`groups.inline` 是未被环境引用的分区，可能包含媒体消费者；查看各项 `citations[].via` 区分来源。旧生成索引仍存在时，可用 `[statistics].exclude = ["appendix-c.md"]` 排除它的声明链接；其中人工撰写的编号环境仍计入环境次数。

其他确需保留的书库自有派生任务可继续使用 `./tbook sync --book <slug>` 与只读的 `--check`。在 `book.toml` 的 `[derived].command` 声明显式命令参数数组，以仓库根目录为工作目录，不经过 shell；`python3` 使用当前工具解释器。生成器支持 `--check`，只写内容实际变化的产物，不把全书统计写回源码。无配置的书不执行额外命令。

`viz-thumbs.mjs` 为每页保存 `.stills.json`，保存在本地，不提交。它按页面、共享运行时、配色、字体、锁文件、工具及包版本的内容摘要核对输入，并核对每张成品图片的摘要；无变化时直接返回，不启动 Chromium。增引一张卡只补该卡，移除引用会清理无消费者的静帧；输出缺失、被修改或清单损坏会重出。正文普通措辞或源文件时间戳变化不触发图片重出。

页面若只通过共享服务器把锁文件用于 `<a>` 的证据链接地址，既不读取锁数据，也不在画面中显示提交号、声明摘要等锁字段，可在登记项声明 `"capture_lock": "links"`。这时锁变化仍触发结构与证据检查、刷新发布链接，但不使静帧像素失效；默认 `"all"` 保持完整锁依赖。只有确认上述前提成立才能采用此声明，任意脚本读取或显示锁字段时保留默认值。

浏览器套件的 `dependencies.json` 可用 `@lean-links` 声明仅供共享证据链接检查读取锁文件，替代整个锁文件的普通依赖。该声明把这部分责任交给每次钉版都运行的结构／静态证据校验；直接读取锁数据进行其他断言的套件仍登记 `trureturing.lock.json`。页面和测试源码变化仍照常执行回归。

只读取登记表中本页面条目的套件可用 `@registry-entry` 替代登记表文件路径；新增或修改其他条目不重跑该套件。会检查其他页面、全表计数或登记顺序的套件仍保留整个 `visualizations.json` 的依赖。

```bash
node tools/node/viz-thumbs.mjs <book> <id> --check  # 不写入，不启动浏览器
node tools/node/viz-thumbs.mjs <book> <id> --force  # 显式重采样，如核对另一渲染环境
```

清单证明源码与已生成图片的对应关系，不替代数学、页面行为或画面质量验收。首次引入清单需实际生成，不能给未经采样的旧图补签。普通措辞、钉版或统计变动先运行同步并看实际差异；只有改变的画面需要重新查看。静态 SVG 仍由脚本生成并逐字节核对；生成内容未改变时不重写。
