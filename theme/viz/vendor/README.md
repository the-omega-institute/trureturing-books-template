# 第三方运行时 · Vendored runtime

本目录随共享运行时发布为 `<slug>/viz/assets/vendor/`。页面不直接加载这里的文件：造型核心 `../solid-core.js` 以相对自己的路径导入它们，`kit.solid`（`theme/viz/kit.js`）第一次被调用时才取这个核心，没有画实体的页面不多下载任何东西；视频引擎导入同一个核心。语法检查（`viz-validate`）跳过本目录。

These files are published with the shared runtime as `<slug>/viz/assets/vendor/`. Pages never load them directly: the modelling core `../solid-core.js` imports them relative to itself, and the first call of `kit.solid` (`theme/viz/kit.js`) fetches that core, so a page that draws no solid downloads nothing more; the film engine imports the same core. The syntax check (`viz-validate`) skips this directory.

## three.js

| | |
| --- | --- |
| 包 package | three@0.187.0（npm，2026-10-30 发布） |
| 来源 source | `npm pack three@0.187.0`。优先取包内的压缩模块；只发行 ES 源码时，以锁文件中的 Rolldown 压缩两个入口，保留许可与相对导入 |
| 许可证 licence | MIT，见 `three.LICENSE`（包内 `LICENSE`）；两个文件开头的 `@license` 头保留 |
| 体积 size | 88777 + 102441 字节（gzip -9），未压缩 371025 + 391461 字节 |

校验和 checksums (sha256, checked by `tools/tests/test_viz_solid.py`):

- `201d1e2633322537a7f6c70b659faea41f4184579a3c6a246edc5551cbbffb2b`  `three.module.min.js`
- `c12f5887bcd767cc3120425fcab79a626a373e61423db79aee94d50268d1dfe8`  `three.core.min.js`

升级：换成新版本的同名两个文件与 `LICENSE`，更新上表与校验和，运行 `PYTHONPATH=tools .venv/bin/python -m unittest tools.tests.test_viz_solid` 与示例专著的浏览器测试，并在截图里亲眼看实体页面。

To upgrade: replace the two files and the licence with those of the new version, update the table and the checksums, run `tools/tests/test_viz_solid.py` and the example book's browser suites, and look at the solid pages in the screenshots.
