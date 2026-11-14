# Trip Count 出差天数统计

通过「出门 / 回家」两个按钮记录出差段,按年、月统计出差天数,并给出累计出差次数与最长单次出差。
段内每天自动计为一个出差天,**当天往返也算 1 天**。
数据持久化在集成自己的 `.storage` 文件中,**重置 Home Assistant 数据库不影响历史记录**。

## 安装

### 手动安装
1. 将 `custom_components/trip_count` 整个文件夹复制到 Home Assistant 配置目录下的 `custom_components/` 中
2. 重启 Home Assistant
3. 设置 → 设备与服务 → 添加集成 → 搜索“出差”或“Trip Count”

### HACS 安装(推荐)
1. HACS → 集成 → 右上角菜单 → 自定义存储库 → 添加本仓库(类别:集成)
2. 安装并重启 Home Assistant

## 使用

- 出门时按下 **出门** 按钮(或调用 `trip_count.depart` 服务)→ 开启一个出差段
- 回家时按下 **回家** 按钮(或调用 `trip_count.back` 服务)→ 结束当前出差段
- 段内每天(含首尾两天)自动计为一个出差天,当天往返计 1 天
- 忘记按键时:先按「回家」闭段,再用 `trip_count.mark_day` 补录 / `trip_count.undo_day` 撤销修正

## 实体

| 实体 | 说明 |
|---|---|
| `button.*_depart` | 出门(开段) |
| `button.*_back` | 回家(闭段) |
| `binary_sensor.*_trip_active` | 出差中(ON=进行中;属性含开始时间 `since` 与出差第 N 天 `day_n`) |
| `sensor.*_days_<年份>` | 该年出差天数,每年一个,含各年明细属性 |
| `sensor.*_days_month` | 本月出差天数,含当年逐月明细属性 |
| `sensor.*_trips` | 累计出差次数,含各年次数属性 |
| `sensor.*_longest` | 最长单次出差天数,含起止时间属性 |
| `switch.*_cleanable` | 可清扫开关:出门自动关,开满 48 小时自动关 |

实体 ID 由 HA 按名称自动生成,可在实体注册表中自定义。实体显示名走翻译键
(`strings.json`/`translations/*.json` 的 `entity` 段):中文界面显示中文,英文
界面显示英文。条目标题有意留空、设备不设 name,最终标题显示走 HA 的
「条目标题(空)→ 集成名」回退链,端到端外观以后续真机验收为准。

## 服务

| 服务 | 说明 |
|---|---|
| `trip_count.depart` | 开段(出门);已在出差中时忽略 |
| `trip_count.back` | 闭段(回家);没有进行中的出差时忽略 |
| `trip_count.mark_day` | 补录出差天,字段 `date`(必填);相邻出差段自动合并为同一次出差 |
| `trip_count.undo_day` | 撤销出差天,字段 `date`(必填);当天处在进行中的出差段内时会被拒绝 |

## 面板与卡片

**FumihaHub 面板页**（年历热力图+月视图 24 小时条带+点格补录/修正）:安装 FumihaHub 壳后自动挂入侧栏「出差天数统计」;未装壳时页面不可达(已知边界,不影响其余功能)。REST API 为 `GET /api/trip_count/data`(读时派生统计)与 `POST /api/trip_count/{mark_day,undo_day}`,权限与服务层同权:任意登录用户即可读写,无管理员门槛。面板与卡片界面文案为中文单语发布(不随 HA 语言切换;实体名仍走双语翻译键)。

**Lovelace 卡片**(迷你年历热力图,读同一 REST API):

1. 设置 → 仪表盘 → 右上菜单 → 管理资源 → 添加资源
2. URL 填 `/trip_count/www/trip-count-card.js`,类型选 **JavaScript 模块**
3. 仪表盘添加手动卡片:

```yaml
type: custom:trip-count-card
# title: 出差天数统计   (可选)
# year: 2026           (可选,默认当前年)
```

## 数据与补录

- 数据保存在 `.storage/trip_count.<entry_id>` 的出差段列表中,独立于 recorder 数据库
- 年度天数、月度小计、出差次数、最长单次均为读时派生,不落盘,不存在双账本漂移
- 漏按的出差天用 `trip_count.mark_day` / `trip_count.undo_day` 服务补录或撤销

## 常见问题

**Q: 当天往返怎么算?**
A: 按「标记了就算一天」口径,出差段覆盖的每个自然日(含首尾)计 1 天,当天往返也计 1 天。

**Q: 忘了按「回家」怎么办?**
A: 回来后补按一次「回家」即可,段的天数按实际覆盖日期自动派生,无需补算;个别日期有出入再用 `mark_day` / `undo_day` 修正。

## 许可证

MIT
