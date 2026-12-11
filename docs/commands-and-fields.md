# 请求字段和参照关系

- `consignment-depot` 读取 branch, street_km, gate_cm，关联 无外部记录。示例请求 `{"ref": "depot-river", "branch": "石湾仓", "street_km": 12, "gate_cm": 210}`。
- `consign-agreement` 读取 client, minimum_price, sale_allowed，关联 depots。示例请求 `{"ref": "permit-oak", "client": "石桥旧屋", "minimum_price": 120, "sale_allowed": true, "depots": "depot-river"}`。
- `furniture-lot` 读取 category, material, length_cm, depth_cm, ask，关联 agreements。示例请求 `{"ref": "oak-desk", "category": "desk", "material": "oak", "length_cm": 116, "depth_cm": 58, "ask": 150, "agreements": "permit-oak"}`。
- `pickup-slot` 读取 weekday, opening, finish, slots，关联 depots。示例请求 `{"ref": "r-thurs", "weekday": 4, "opening": 600, "finish": 840, "slots": 2, "depots": "depot-river"}`。
- `lift-check` 读取 team, safe_cm, max_weight_kg，关联 lots, calendar_slots。示例请求 `{"ref": "lift-oak", "team": "石湾两人组", "safe_cm": 95, "max_weight_kg": 80, "lots": "oak-desk", "calendar_slots": "r-thurs"}`。
