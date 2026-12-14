## Agent skills

### Issue tracker

Issues live in this repo's GitHub Issues, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five canonical triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### 前端原型与验收

桌面端 V2 的 12 个视图已于 2026 年 12 月 14 日全部定稿，遵循 [页面验收清单](docs/ui-review.md)。保留 docs/ui-v2 中的定稿快照供回归比对。每个页面均由本轮负责设计的助手先制作可运行的前端原型，交用户审查选定。后续智能体不得自行设计、补画或重写页面。正式开发直接沿用用户选定的页面源码、组件、样式与交互，仅接入实际数据和业务逻辑。未定稿的页面或涉及视觉、交互的变更须先交用户审查。
