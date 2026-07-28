# 正式评测产物

本目录只保留可作为当前技术结论证据的正式产物。开发扫参、临时诊断和被替代的旧报告不进入公开仓库。

## Retrieval V7

| 路径 | 内容 |
|---|---|
| `retrieval_v7_preflight.json` | overlap、source basis 和数据结构预检 |
| `retrieval_v7_sealed_bm25_formal/` | BM25 正式运行 |
| `retrieval_v7_sealed_hybrid_formal/` | Hybrid RRF 正式运行 |
| `retrieval_v7_sealed_adaptive_formal/` | Adaptive 正式运行 |
| `retrieval_v7_sealed_comparison/` | 配对比较、Bootstrap CI 与 locked rule |

## Agentic

| 路径 | 内容 |
|---|---|
| `agentic_rag_v3_preflight.json` | V3 静态预检 |
| `agentic_rag_v3_sealed_formal/` | 12/24 失败发现报告 |
| `agentic_rag_v4_preflight.json` | V4 零 query/template overlap 与 Planner reachability |
| `agentic_rag_v4_sealed_formal/` | 23/24 控制契约、自然对照与 8/8 受控恢复 |

每个正式目录同时保存：

- `.json`：逐 Case、运行时、哈希、Trace 摘要和指标。
- `.md`：便于人工阅读的摘要。

V4 正式结果来自当时的未提交工作树，commit `6fee827` 只是邻近逻辑快照，
不是可逐字节重建的执行源码归档。其后代码修复了正式运行发现的比较截断问题；
报告仍原样保留，未回写成 24/24。

方法、指标口径、历史命令、当前回归方式和诚实边界见
[`docs/evaluation.md`](../../docs/evaluation.md)。
