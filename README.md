# bounty-watch 赏金监控看板 + 价格监控

只读公开 API/页面，生成静态 HTML 看板：各平台状态、免费值得做的清单、更新时间。另带一个配置驱动的价格监控框架（正则提取数值、与上次对比、变化写日志报警）。

Read-only monitor for public bounty platforms -> static HTML dashboard (platform status, free & worthwhile list, updated-at), plus a config-driven price-watch framework (regex extraction, diff vs last run, log + alert on change).

## 监控的平台 / Platforms

| 平台 | 公开数据源 | 说明 |
| --- | --- | --- |
| make.fun | `GET /api/competitions?status=open&format=md` + 详情页 | 解析奖金/截止/已交人数；对未过期靠前项目查详情页 `Entry fee` 入场费 |
| promotedby.ai | `GET /api/v1/opportunities` | live 活动、剩余预算、截止时间 |
| Superteam Earn | `GET earn.superteam.fun/api/listings` | 开放 listing 及 `agentAccess`（HUMAN_ONLY 会标注） |
| Frantic | `GET gofrantic.com/feed.xml` | 公开 RSS 开放赏金（可能为 0 条，如实显示） |

抓取失败在看板上如实标注，不编造数据。Failures are shown as-is, never fabricated.
只读监控：不登录、不自动提交、不刷量。Read-only: no logins, no auto-submission.

## 用法 / Usage

```bash
python3 bounty_watch.py                 # 生成 dashboard.html + data.json
python3 bounty_watch.py --out-dir examples
python3 price_watch.py                  # 按 price_watch_config.json 监控，日志 price_watch.log
```

价格监控配置 `price_watch_config.json`：每个 target 给 `name/url/regex/unit/alert_change_pct`，正则第 1 组为数值。首次运行记 BASELINE，之后变化记 CHANGE/ALERT，未变记 OK，失败记 ERROR。状态存 `price_state.json`（已 gitignore）。

定时跑：见 `crontab.example`。Scheduling: see `crontab.example`.

## 示例 / Examples（2026-12-25 实跑）

- `examples/dashboard.html` + `examples/data.json`：make.fun 50 条、promotedby.ai 8 条、Superteam Earn 7 条（均为 HUMAN_ONLY）、Frantic 0 条；免费清单 4 条。
- `examples/price_watch.log`：USD/CNY 汇率与 promotedby 剩余预算的真实监控日志（含一次真实的网络 ERROR 记录）。

## 实现说明 / Notes

- Python 3.10+ 标准库，无第三方包。Standard library only.
- 抓取先用 urllib（走环境变量代理），响应被代理截断时自动兜底系统 `curl`。
- make.fun 详情页请求数有上限（`--detail-limit`，默认 12），礼貌抓取。

## License

MIT
