# 改模进度分叉 · 验收脚本

四支脚本，全部自带后端（临时 DB，自起自停），可重复跑。

前置：`python3 -m venv /tmp/tsvenv && /tmp/tsvenv/bin/pip install -r backend/requirements.txt`
前端走查另需 `cd frontend && npm install && npm install --no-save jsdom@25`。

| 脚本 | 验什么 | 跑法 |
|------|--------|------|
| `mode_change_checks.py` | 两臂×两方向、作废后新单干净、保进度一次拨到目标、审计对齐、并发、故障回滚 | `/tmp/tsvenv/bin/python scripts/mode_change_checks.py` |
| `interleave_mode_rebase.py` | 改模与拧/拨交错半截（暂停钩子开并发窗，两方向 + 作废臂） | `/tmp/tsvenv/bin/python scripts/interleave_mode_rebase.py` |
| `remaining_diff_checks.py` | 剩余是否清空对拍：同一夹具两口径四格对照表 | `/tmp/tsvenv/bin/python scripts/remaining_diff_checks.py` |
| `ui_mode_walkthrough.mjs` | 用 jsdom 挂真实 React 页面，走查改 mode 后的 mode 列 / local / 剩余 / 轨灯 / 拨拧入口 | `node scripts/ui_mode_walkthrough.mjs` |

## 口径

- **作废进度**：改模即终结本单，剩余清空、旧轨入口灰、旧剩余不可续；设备回空闲，可开新单且无旧剩余。
- **保留进度**：设备 local 不动、目标不动，剩余不变；现役轨切到新 mode，旧轨灰；步进口径允许一次拨到目标。
- 单一进度口径：`remaining = target − device.local`，只此一处推导；单终结后读侧返回 `null`。
- 改模全程 `BEGIN IMMEDIATE` 事务，任一故障点中断即回滚到改模前。

## 测试钩子（默认关闭）

设 `TIMESLEW_TEST_HOOKS=1` 才生效：
- `TIMESLEW_FAULT_MODE_CHANGE=<ticket_updated|audit_written|projection_written>` 注入中途故障。
- `TIMESLEW_PAUSE_MODE_CHANGE=after_ticket_update` + `TIMESLEW_PAUSE_SECONDS` 开并发窗。
