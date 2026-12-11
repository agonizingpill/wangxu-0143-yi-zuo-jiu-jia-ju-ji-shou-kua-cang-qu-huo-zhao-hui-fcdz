# 业务操作路径

石湾旧物合作社从三个转运仓取货。客服接到自提请求时合并材质类别及车门适配候选，再核对寄售权限、装运人员和当日仓口余量。

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `consignment-depot` | `{"vehicle_class": "van", "depot_name": "石湾仓"}` |
| depots | `consign-agreement` | `{"agreement_state": "listed", "venue": "石湾仓"}` |
| agreements | `furniture-lot` | `{"transfer_width": 58, "label": "oak desk"}` |
| depots | `pickup-slot` | `{"window_size": 240, "booking_kind": "staffed"}` |
| lots、calendar_slots | `lift-check` | `{"handling": "pair", "in_door": 1}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。


`reserve-furniture-collection` 携带 `handoff`、`day`、`buyer`、`vehicle_width_cm` 与所见 `lot_revision`。一次只能为一个取货人预留。`verify-furniture-permit` 按 `permit` 重验。发现禁止寄售时由管理员提交 `block-furniture-sale` 的 `lot` 和 `notice`。
