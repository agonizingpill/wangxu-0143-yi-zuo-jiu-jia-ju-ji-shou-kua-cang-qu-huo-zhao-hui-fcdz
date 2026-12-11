# 移坐 · 旧家具寄售跨仓取货召回

石湾旧物合作社从三个转运仓取货。客服接到自提请求时合并材质类别及车门适配候选，再核对寄售权限、装运人员和当日仓口余量。

## 工作台命令

| 操作 | HTTP / CLI 命令 | 主输入 | 结果字段 |
|---|---|---|---|
| 寄售交接仓 | `consignment-depot` | branch, street_km, gate_cm | vehicle_class, depot_name |
| 寄售物权协议 | `consign-agreement` | client, minimum_price, sale_allowed | agreement_state, venue |
| 寄售实测家具 | `furniture-lot` | category, material, length_cm, depth_cm, ask | transfer_width, label |
| 自提窗口 | `pickup-slot` | weekday, opening, finish, slots | window_size, booking_kind |
| 装运工位签收配置 | `lift-check` | team, safe_cm, max_weight_kg | handling, in_door |

首次启动需要 Python 3.11.2，无需安装依赖。数据库默认写到 `data/service.sqlite3`。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app commands --role operator
python3 -m app call inspect-lift-check --body '{"ref": "lift-oak"}' 
python3 -m unittest
pytest -q
docker compose up -d --build --wait
```

HTTP 的 `POST /session` 接收 `role` 与 `password`，业务指令由 `POST /commands/<命令>` 执行。观测、操作、管理角色的本地开发密码依次为 `viewer-demo`、`operator-demo`、`admin-demo`。

每个业务命令都有 `inspect-`、`history-`、`withdraw-` 和 `list-` 对应入口。首次登记使用 0 版；更新携带 `expected_revision`。查询会逐层核对发布或撤回记录。只有管理角色可撤回记录，历史读取限于操作和管理角色。

运行说明见 [HTTP 命令](docs/http.md)、[持久化](docs/persistence.md)、[业务操作](docs/workflow.md)。采用 MIT 许可证。


## 在线接口

召回受限于寄售协议、取货日、上车通道和地点。材质/分类与尺寸通路分别排序融合。预留与取货复核均即时重验并落库。

```sh
python3 -m app call recall-collectable-furniture --body '{"query": "oak desk", "day": "2026-12-10", "vehicle_width_cm": 90}'
```

确认数据的在线传播时，查询 `inspect-lift` 可读取持久化回执。
