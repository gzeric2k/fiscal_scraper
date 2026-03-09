# 客户端迁移指南（三阶段：Discover → Resolve → Query）

本文用于指导 MCP client 从旧的“直接按 `metric_query` 查询”迁移到新的三阶段协议，避免不规范 metric 导致误查、混查。

## 背景

旧方式中，客户端常直接调用：

- `get_metric_timeseries_sql(ticker, metric_query, ...)`
- `get_latest_metrics_sql(ticker, metric_queries, ...)`

当 `metric_query` 是模糊词（如 `revenue`）时，可能触发跨指标/跨报表歧义。

现在已落地三阶段协议，并将查询接口默认改为 `strict=true`。

---

## 新协议（必须遵循）

### 阶段 1：Discover（发现候选）

调用：`discover_ticker_metrics(...)`

建议参数：

- `ticker`（必填）
- `period`（建议必填：annual/quarterly/...）
- `statement_type`（强烈建议填，减少歧义）
- `search_term`（可选，用于缩小候选）

目标：拿到当前 ticker 范围内真实可用的 canonical metric 列表（`metric_key` + `metric_name`）。

### 阶段 2：Resolve（严格解析）

调用：`resolve_metric_query_sql(...)`

输入：用户输入的 `metric_query` + 查询范围（ticker/period/statement_type）

返回状态：

- `EXACT_ONE`：唯一命中，可查询
- `AMBIGUOUS`：多候选，客户端必须二次确认
- `NOT_FOUND`：未命中，客户端应展示 suggestions 并要求重选

### 阶段 3：Query（严格查询）

调用：

- 时序：`get_metric_timeseries_sql(..., strict=true)`
- 快照：`get_latest_metrics_sql(..., strict=true)`

规则：

- 默认 `strict=true`
- 建议传入阶段2返回的 `resolved_metric_key`
- 响应包含 `accepted_metric_key`（用于审计与前端展示）

---

## 推荐调用顺序（单指标）

1. `discover_ticker_metrics(ticker, period, statement_type, search_term)`
2. `resolve_metric_query_sql(ticker, metric_query, period, statement_type)`
3. 若 `status=EXACT_ONE`，调用 `get_metric_timeseries_sql(..., strict=true)`

伪代码：

```python
discover = discover_ticker_metrics(
    ticker="NASDAQGS-NFLX",
    period="annual",
    statement_type="income-statement",
    search_term="revenue",
    limit=20,
)

resolved = resolve_metric_query_sql(
    ticker="NASDAQGS-NFLX",
    metric_query="Total Revenues",
    period="annual",
    statement_type="income-statement",
)

if resolved["status"] == "EXACT_ONE":
    rows = get_metric_timeseries_sql(
        ticker="NASDAQGS-NFLX",
        metric_query=resolved["resolved_metric_key"],
        period="annual",
        statement_type="income-statement",
        strict=True,
        limit=12,
    )
else:
    # AMBIGUOUS / NOT_FOUND: 引导用户选择候选
    pass
```

---

## 批量查询（dashboard）迁移

旧方式：直接把自然语言词列表丢给 `get_latest_metrics_sql`。

新方式：

1. 对每个 query 先走 `resolve_metric_query_sql`
2. 仅将 `EXACT_ONE` 的 key 放入最终查询
3. 对 `AMBIGUOUS/NOT_FOUND` 在 UI 层展示候选和修正建议

说明：`get_latest_metrics_sql(..., strict=true)` 已支持逐项返回状态，不再静默失败。

---

## 错误处理规范（客户端）

### 1) `EXACT_ONE`

- 直接进入查询
- 缓存 `resolved_metric_key`（建议按 ticker+period+statement_type 维度缓存）

### 2) `AMBIGUOUS`

- 展示 `candidates`
- 必须让用户选择具体 metric（key/name）
- 禁止自动随机挑选

### 3) `NOT_FOUND`

- 展示 `suggestions`
- 引导用户改写 query 或回到 discover 搜索

---

## 兼容与灰度策略

短期兼容：

- 旧 client 可临时使用 `strict=false`（不推荐）

迁移建议：

1. 第一周：上线 discover+resolve，查询先保留 `strict=false`
2. 第二周：默认改 `strict=true`，失败回退到 resolve 提示
3. 第三周：移除前端/agent 对模糊 query 直查依赖

---

## 常见问题

### Q1：是否要先返回 `fact_financial_metric` 全量 metrics？

不建议。应优先使用字典/候选层（`discover_ticker_metrics`），避免数据量过大和重复行。

### Q2：为什么还保留 `strict=false`？

仅用于过渡兼容老 client。新 client 应全部使用三阶段协议。

### Q3：`metric_name` 和 `metric_key` 选哪个？

优先用 `metric_key`（稳定、可审计、跨调用一致）。
