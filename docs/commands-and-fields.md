# 请求字段和参照关系

- `consignment-depot` 读取 branch, street_km, gate_cm，关联 无外部记录。示例请求 `{"ref": "depot-river", "branch": "石湾仓", "street_km": 12, "gate_cm": 210}`。
- `consign-agreement` 读取 client, minimum_price, sale_allowed，关联 depots。示例请求 `{"ref": "permit-oak", "client": "石桥旧屋", "minimum_price": 120, "sale_allowed": true, "depots": "depot-river"}`。
- `furniture-lot` 读取 category, material, length_cm, depth_cm, ask，关联 agreements。示例请求 `{"ref": "oak-desk", "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 150, "agreements": "permit-oak"}`。
- `pickup-slot` 读取 weekday, opening, finish, slots，关联 depots。示例请求 `{"ref": "r-thurs", "weekday": 4, "opening": 600, "finish": 840, "slots": 2, "depots": "depot-river"}`。
- `lift-check` 读取 team, safe_cm, max_weight_kg，关联 lots, calendar_slots。示例请求 `{"ref": "lift-oak", "team": "石湾两人组", "safe_cm": 95, "max_weight_kg": 80, "lots": "oak-desk", "calendar_slots": "r-thurs"}`。

## 石湾装车派工

- `register-loading-worker`（别名 `register-worker`）读取 `worker`/`worker_name`、`day`、`start_minute`/`opening`、`finish_minute`/`finish`。示例：`{"worker": "阿林", "day": "2026-12-10", "start_minute": 600, "finish_minute": 630}`。
- `register-loading-task`（别名 `register-workstation`、`loading-task`）读取 `ref`、`kind`/`category`、`required_workers`、`station_ref`、`lot_ref`、`buyer`、`application_ref`、`priority`。大柜用 `required_workers: 2`，矮凳用 `required_workers: 1`。
- `assign-workers`（别名 `plan-loading-shift`、`dispatch-loading-shift`、`assign-loading`）读取 `day`、`workers`，或内联 `tasks`/`assignments`；返回 `assignments`、`worker_assignments`、`tasks`、`released`、`waiting` 和方案版本。
- `record-leave`（别名 `record-worker-leave`、`submit-leave`、`report-leave`）读取 `ref?`、`worker`、`day`、`reason`；重复回执返回 `duplicate=true`，并自动重算现行派工。
- `worker-workstation`（别名 `inspect-worker-workstation`、`find-worker-workstation`）按姓名返回当前工位、货物、买家和请假状态；支持 `林`/`alin`、`青`/`qing` 等别名。
- `inspect-workstation-staffing`（别名 `workstation-staffing`、`inspect-station-staffing`）读取单个 `ref`（任务、工位或既有 `lift-check` 引用），返回 `required_workers`、`staffing_count`、`assigned_workers`、`sufficient`。
- `workstation-staffing-batch`（别名 `inspect-workstations`）读取 `refs` 或 `day`，一次返回十件货的当班人手。
- `staffing-rounds` 读取 `rounds`（默认 30）、`threshold_ms`（默认 25）和 `refs`，返回达标轮数与延迟统计。
- `gate-check`（别名 `loading-gate-check`、`verify-loading-gate`）返回每个取货申请的 `released`/`waiting_next_shift` 决定和原因码。
- `inspect-loading-plan`、`list-loading-plans`、`history-loading-dispatch` 读取方案版本、请假记录和派工审计。
- 整段故事可用 `python3 -m app loading-scenario` 重放；详见 [loading-scenario.md](loading-scenario.md)。
