# HAP 工作表索引规范

## 一、核心契约

按需调用 `get_worksheet_index_list` 定位真实索引并核对本次操作所需状态，已有有效结果直接复用。创建时检查配额；创建或修改索引字段时从 `availableFields` 中选择字段，不使用显示名称或猜测字段 ID。仅改名依据 `canRename=true` 使用 `rename_worksheet_index`，不检查创建配额、不重新选择字段，不用完整更新或删除重建绕过不可改名限制。

```json
{
  "worksheet_id": "<worksheetId>",
  "type": "normal",
  "name": "idx_customer_sign_date",
  "fields": [
    { "field": "biz_customer", "mode": "ascending" },
    { "field": "biz_sign_date", "mode": "descending" }
  ]
}
```

- `type`：`normal` 或 `unique`，不支持 `fullText`。
- `fields`：1～32 个有序字段；`mode` 为 `ascending` 或 `descending`。
- 自定义索引配额以 `get_worksheet_index_list` 返回的 `customIndexCount < customIndexLimit` 为准（系统自动创建的 `index_rowid` 及系统智能索引不占配额，以 `canEdit`/`canRename`/`canDelete` 为准，不可随意修改或删除），达到上限时直接跳过新建。
- 单个索引最多包含 1 个 `dataType=select` 字段，以 `get_worksheet_index_list.availableFields[].dataType` 为准。

## 二、设计规则

- 优先用于数万行以上的大表及稳定高频查询，小表通常无需创建；控制索引数量，避免在低区分度字段上建过多索引增加写入维护开销。
- 经常联合查询的条件优先合建单个复合索引，而非多个单字段索引；复合索引遵循最左前缀原则，字段顺序必须与高频筛选条件一致且高区分度字段优先靠前，排序方向尽量与高频视图默认排序一致。
- 避开低效或难命中场景：否定条件（不等于、不包含）、模糊匹配（包含、开头或结尾为）、为空判断、`OR` 条件、选项单一值占比超过 30%，以及开启“按拼音排序”的文本字段通常无法有效利用索引加速。

## 三、唯一索引

- `unique` 会强制字段组合全表唯一，不只是查询优化。
- 仅新建唯一索引、改为唯一或改变唯一字段组合时检查相关数据；复用有效检查结果，缺少时用 `isempty` 精确计数、`get_record_pivot_data` 按目标字段组合统计重复。覆盖不完整或数据不满足当前唯一性契约时停止该索引写入，报告具体缺口，不自行清理记录或改变字段约束。
- 普通索引、仅改名称或删除索引不为唯一性查询记录；已确认空表无需再做重复值统计。
- 唯一索引字段应设置为必填；允许为空时，全表通常只能存在一条空值记录。
- 若只读检查 `get_worksheet_index_list` 发现已有索引处于 `state="failed"`，说明后台构建失败（唯一性约束未生效，但仍占 1 个自定义配额）；若正常记录与可见回收站均无重复或多空值，多因超过 60 天或批量删除的隐藏残留数据导致，提示用户在回收站执行「立即清空」后再更新或重建该索引。

## 四、验证与安全

- 创建或结构更新返回明确状态和 `indexId` 即可直接记账收口；写回执 `operationState=queued` 或 `success` 均只表示已受理，大表后台构索引耗时可能较长且最终结果会通知用户，搭建与修订写入后不等待、轮询或回查构建终态（仅只读检查索引列表时识读 `state="failed"` 含义）。改名、删除成功即收口，结果不明才定向核查。
- 删除以索引列表的 canDelete=true 为依据；唯一索引删除后不再强制该字段组合唯一。修订授权与最小检查遵循 hap-revision-safety。
- 索引创建、结构修改和删除分别使用 `create_worksheet_index`、`update_worksheet_index`、`delete_worksheet_index`，参数与限制以当前 MCP Schema 为准。
