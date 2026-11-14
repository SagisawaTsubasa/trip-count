# trip_count — 出差天数统计集成 · 设计文档

> 归档日期:2026-08-31
> 目标 HA 版本:2026.1.3
> 状态:设计完成,待实施(暂不编译)

## 1. 背景与目标

原自动化 `auto.txt`(离家自动化)通过蓝牙设备群传感器判断"人在不在家",
用 timer/counter 循环统计离家小时数,并附带关灯/关空调/新风/可清扫等联动。主要痛点:

- 统计逻辑(counter)依赖 recorder 数据库,**重置数据库后半年出差记录丢失**
- 计数口径不清晰,容易变成"365天内不在家"的滚动概念

**目标**:把"统计出差天数/小时"抽成独立自定义集成 `trip_count`,
数据持久化在集成自己的 `.storage` 文件里(**独立于 recorder 数据库,重置数据库不丢**),
并提供可配置、可手工补录的 UI。

## 2. 核心决策

1. **年数据带年份抬头**:按年份生成独立传感器实体(如 `sensor.trip_count_away_days_2026`),
   名称直接带年份,避免"滚动365天"的混淆;历史年份数据永久保留。
2. **小时计数只看近7天**:不做年度累计,按日归档、滚动保留最近 7 天;
   `sensor.trip_count_away_hours_7d` 状态=近7天合计,attributes 含今日/本次。
3. **计天边界时刻可配置**:默认 0(午夜),选项里可改为 0–23 任意整点;
   每天到达该时刻仍在外 → 当年天数+1。重启/回家时按该边界补算。
4. **可清扫开关**:`switch.trip_count_cleanable`,离家自动 OFF、保持 ON 满 48h 自动 OFF,
   可手动开关,供其他自动化(扫地机联动)读写;不做具体品牌直连(兼容性问题)。

## 3. 实体设计

| 实体 | 类型 | 状态含义 |
|---|---|---|
| `binary_sensor.trip_count_away` | 状态开关 | ON=离家 / OFF=在家 |
| `sensor.trip_count_away_days_<年>` | 天计数 | 该年累计离家天数(每年动态新增一个) |
| `sensor.trip_count_away_hours_7d` | 小时计数 | 近7天累计离家小时(滚动) |
| `switch.trip_count_cleanable` | 可清扫开关 | 离家自动OFF;开满48h自动OFF |

传感器 attributes:各年天数明细、本次出差开始时间、本次已在外天数/小时、今日小时。

## 4. 计数逻辑

### 跨边界计天
- 状态变"离家" → 记录 `away_since`
- 每天到达 `boundary_hour`(默认 0 点)时仍在外 → `days[边界时刻所在年份] += 1`
- 回家 → 结算(补算漏掉的边界),`away_since` 置空

### 小时快照(防重复计数)
`away_since` 语义是"上次结算时刻"。每次结算(边界、回家、重启、周期刷新)执行:

```
hours += (now - away_since) / 3600
away_since = now
```

任何路径都不会重复累加。小时按日归档到 `daily_hours[YYYY-MM-DD]`,只保留最近 7 天。

### 边界场景
- 当天短出(10:00 出、20:00 回)→ 0 天,计 10 小时
- 周一 10:00 出、周三 20:00 回 → 2 天(周二、周三边界),约 58 小时
- 跨年(12/31 出、1/2 回)→ 天归到边界时刻所在年份
- HA 停机跨边界 → 启动/回家时按 `last_counted` 日期补算
- 蓝牙抖动快速 出/回 → 按段结算,不重复计数

## 5. 持久化

路径 `.storage/trip_count.<entry_id>`(与 config entry 同目录,独立于 recorder 数据库):

```json
{
  "version": 1,
  "days": { "2025": 180, "2026": 30 },
  "daily_hours": { "2026-08-25": 5.0, "2026-08-26": 12.5 },
  "away_since": "2026-08-31T08:00:00+08:00",
  "last_counted": "2026-08-31",
  "boundary_hour": 0,
  "cleanable_until": "2026-08-31T20:00:00+08:00"
}
```

每次边界跨过 / 状态变化 / 周期任务(5 分钟)立即保存。

## 6. 配置流程

- **首次向导**:选监测实体(过滤 sensor/binary_sensor)+ "不在家"状态值
  (逗号分隔可多个,预填 `设备群 - 离线`)+ 计天边界时刻(下拉 0–23)
- **选项页**:修改实体/状态值/边界时刻;**按年份选择 + 手工修改该年天数**
  (用于补录丢失的上半年出差记录)

## 7. 与原自动化的对齐(auto_v2.yaml)

- **删除**:timer/counter 计时循环、T3(计时器 idle)触发、`yi_qing_sao` 分支
- **保留**:离家关灯/关空调/新风 20%
- 触发条件改用 `binary_sensor.trip_count_away`(对"不在家状态值"多值更稳)
- 原 `auto.txt` 保持不动,改动另存为 `auto_v2.yaml`
- 备注:`chu_chai_que_ren`(出差确认)已是死代码(唯一消费块 `enabled:false`),是否保留由用户决定

## 8. HA 格式规范(2026 官方开发者文档)

- **manifest.json**:`domain`(匹配目录名)、`name`、`version`(SemVer,自定义集成必填)、
  `config_flow: true`、`iot_class: local_polling`、`integration_type: service`、
  `codeowners`、`documentation`、`issue_tracker`
- **实体**:`has_entity_name = True`(强制)、`unique_id = f"{entry.entry_id}_..."`、
  `device_info` 关联集成设备、`should_poll = False`(事件驱动)、
  `_unrecorded_attributes` 排除动态属性出历史、`state_class`
- **config flow**:`VERSION = 1` + `MINOR_VERSION = 1`,用 entity/text/select selector
- **代码风格**:Ruff(`line-length = 88`、isort 分组、常量字母序)、f-string、
  日志用 `%` 格式化、全量类型注解、注释/文档字符串用英文完整句、模块头部 docstring
- **存储**:`homeassistant.helpers.storage.Store`(`async_load` / `async_save`)

## 9. GitHub 仓库规范

```
trip count/
├── README.md                     # 功能/安装/配置/实体/FAQ
├── LICENSE                       # MIT
├── .gitignore
├── hacs.json
├── pyproject.toml                # ruff 配置
├── requirements-dev.txt          # ruff、pytest
├── .github/workflows/ci.yml      # ruff check + format + pytest(3.11/3.13)
├── DESIGN.md
├── auto_v2.yaml
├── tests/test_logic.py           # 纯逻辑单测(不依赖 HA)
└── custom_components/trip_count/
    ├── __init__.py   ├── const.py   ├── logic.py
    ├── entity.py   ├── config_flow.py  ├── sensor.py
    ├── binary_sensor.py  ├── switch.py
    ├── manifest.json  ├── strings.json
    └── translations/zh-Hans.json
```

## 10. 验证方式

- `pytest tests/test_logic.py`:跨边界/跨年/重启补算/7天裁剪/防重复计数
- `python -m py_compile` 全部 `.py` 语法检查(兼容 3.7+,本机可跑)
- `ruff check` + `ruff format --check`
- (可选)Dev Container 内起真实 HA 实例实测

## 11. 待办(Milestone)

- [x] 创建 `custom_components/trip_count` 全部代码
- [x] `tests/test_logic.py` 单测并通过(17 个用例)
- [x] `auto_v2.yaml` 精简自动化
- [x] README、LICENSE、hacs.json、CI 等仓库文件
- [ ] `git init` 初始化仓库并提交
