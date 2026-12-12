# 石湾仓装车派工、请假改派与工位人手查验

固定场景为周四 `2026-12-10` 的 `10:00–10:30`（分钟值 `600–630`），交接仓是
`depot-river`（`branch=石湾仓`）。本班共有十件货：

- 八只大柜：每件需要 **2 人**抬满 30 分钟；
- 两把矮凳：每件需要 **1 人**搬 30 分钟；
- 工人为 `阿林` 与 `阿青`，同一时段每人只能接一件货。

船期硬约束优先于大柜租车按小时计费：两人都到岗时，确定性最优派工是
`阿林 -> 石湾矮凳01`、`阿青 -> 石湾矮凳02`，门口放行两把矮凳；八只大柜
人手不足，等下一班。阿青的晚到请假记录落账后，现行派工只保留
`阿林 -> 石湾矮凳01`，门口只放行这一把。若两人都请假，则十件货全部等下一班。

## 一键重放

```sh
python3 -m app loading-scenario
python3 scripts/run_loading_scenario.py
```

命令在临时 SQLite 库中安装基础夹具和十件货，重放初次派工、阿青请假、
重复请假/重试派工、两人都请假的保存点分支，并执行 30 轮十工位查验。
退出码 `0` 表示 15 项检查全部通过；报告包含直接领域连接与 CLI dispatch
两条性能口径。本机实测两种口径均为 30/30 轮低于 25 ms。

## 主要命令

| 命令 | 角色 | 作用 |
|---|---|---|
| `register-loading-worker` / `register-worker` | operator+ | 登记工人与班次时间 |
| `register-loading-task` / `register-workstation` | operator+ | 登记十件货/工位及所需人数 |
| `register-loading-tasks` | operator+ | 批量登记任务 |
| `assign-workers` / `plan-loading-shift` / `dispatch-loading-shift` | operator+ | 计算并落账唯一派工方案 |
| `record-leave` / `record-worker-leave` / `submit-leave` | operator+ | 登记请假并立即重算现行派工 |
| `worker-workstation` / `inspect-worker-workstation` | 全部 | 按姓名查当前工位和货物 |
| `inspect-workstation-staffing` / `workstation-staffing` | 全部 | 查单个工位当班人手 |
| `workstation-staffing-batch` / `inspect-workstations` | 全部 | 一次查齐十件货 |
| `staffing-rounds` | 全部 | 执行 30 轮查验并统计延迟 |
| `gate-check` / `loading-gate-check` | 全部 | 按取货申请和足额人手返回放行/等下一班 |
| `inspect-loading-plan` / `list-loading-plans` | 全部 | 读取当前派工方案 |
| `history-loading-dispatch` | operator+ | 读取方案版本、请假和派工审计 |

所有命令都注册了常见别名，例如 `dispatch-shift`、`assign-loading`、
`report-leave`、`find-worker-workstation`、`inspect-station-staffing`。

## 幂等与并发

- 请假记录可用固定 `ref`，或由 `(worker, day, reason)` 的 SHA-256 生成自然键；
  同体重试返回 `duplicate=true` 和同一回执，不新增请假记录。
- 派工方案按 `plan_ref + revision` 留版本；状态摘要未变化时重试返回
  `replayed=true`，不插入新的 active 派工。
- `loading_assignments` 对现行 `(worker, day, start, finish)` 和
  `(task, worker)` 建部分唯一索引，数据库层阻止同一工人同时段重复派工。
- HTTP 重试可携带 `Idempotency-Key`；同键同体回放存储结果，同键异体返回
  409。领域自然键保证不带键的网络重试也不会重复派工。

## 性能实现

高频查验只读取 `loading_tasks`、`loading_assignments` 和
`gate_release_decisions`，并有 `workstation_staffing_current` 聚合视图与
`(day, priority, ref)`、`(station_ref)`、`(lot_ref)` 等索引。

`runtime.dispatch` 将 `inspect-*`、`list-*`、`history-*`、`recall-*`、
`verify-*` 和新的工位/门口只读命令路由到池化只读事务，复用按数据库路径
串行化的 SQLite 连接，且不写 `service_events`。验收口径是连续 30 轮、
每轮逐个查齐十件货，至少 29 轮总耗时小于 25 ms。

既有 `inspect-lift-check` 和 `verify-furniture-permit` 的响应也会附带
`staffing_count`、`assigned_workers`、`required_workers` 和
`sufficient_staffing`；旧记录没有装车派工数据时保持原业务状态不变。

## 数据模型

迁移文件：`domain/migrations/060_loading_dispatch.sql`。

- `loading_workers`：工人姓名、显示名和班次窗口；
- `loading_tasks`：十件货、工位/既有 `pickups` 引用、买家取货申请、
  所需人数、时长、时间窗和优先级；
- `worker_leave_records`：晚到请假记录与自然摘要；
- `loading_plans`：不可变方案版本及完整结果 JSON；
- `loading_assignments`：方案中的工人—任务派工行，旧版本置为
  `superseded`；
- `gate_release_decisions`：每个任务最新门口决定
  （`released` / `waiting_next_shift`）。
