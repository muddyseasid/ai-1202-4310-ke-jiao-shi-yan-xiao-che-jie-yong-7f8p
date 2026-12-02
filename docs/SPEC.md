# 科教实验小车借用接口与数据说明

科教器材课务员查询科教活动小车电量需求单时，使用 `POST /api/borrow-cart`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "找 小跑车",
  "facts": {
    "distance_km": 2.0,
    "reserve_percent": 12.0,
    "connector": "mag",
    "max_age": 240,
    "allow_floor": true
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/borrow-cart/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

### 续问（`follows`）语义

续问在沿用前单问题的同时，按下列规则承接或收紧前单条件：

- **事实继承**：续问只给部分 `facts` 时，未给出的字段从前单继承，因此只改目标里程时，前单的接口（`connector`）与保底余电（`reserve_percent`、`allow_floor`）继续生效；续问显式给出的字段（含内联 `接口=`）覆盖前单，本回合显式值与内联接驳器冲突仍返回 `CONFLICTING_INLINE_CONNECTOR`。
- **排除承接**：本回合新增的 `-车型`/`排除:` 与前单已有的排除项取并集；新排除的车型即使命中原搜索词，也不会进入新车位表。
- **失效词义隔离**：词典按生效窗口解读，已过 `until` 的旧词义既不参与改写召回，也不进入排位；重新发布后的新词义独立生效。
- **俗称漂移锚定**：续问若没有重述某个俗称（仅「还有呢」等承接词），而该俗称在当前词典已改指另一款车，不套用新词义，而是沿用前单已锚定的找车词条，避免找错车型并保持排位线索；续问中重新写出俗称时，按当前词典解释。前单锚点与事实随回执持久化，跨进程续问同样成立。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `distance_km` | 数值 | `2.0` |
| `reserve_percent` | 数值 | `12.0` |
| `connector` | 字符串 | `"mag"` |
| `max_age` | 整数 | `240` |
| `allow_floor` | 布尔 | `true` |

查询也接受 ` 接口=值`，可直接提供 `connector`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `charger_coverage` 展示本版业务目录。运行状态的 `traffic.cart_dispatch` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `稀有词匹配与查询覆盖` 文本检索和 `proximity` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
