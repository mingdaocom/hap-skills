# Modify 能力范围与执行边界

> 同源基准：`skills/hap-revision-execution-boundaries` + 跨应用数据源引用规则

本文件供主 Agent 在修订前核对平台 MCP 自动化边界（参数以实时 Schema 与 `../references/hap-domain-*-spec.md` 为准，授权遵循 `./safety-rules.md`）。**完全受限**时首轮直说限制与方向级替代/人工路径，不加载设计指南、不预查结构、不问备份、不试写；**混合场景**先确认可自动范围再推进，受限项列明人工步骤。

## 一、 核心领域能力边界矩阵

| 领域能力 | 自动化支持范围与限制 | 权威领域规范 |
|---|---|---|
| **自定义页面背景** | `style.backgroundColor` 仅支持当前浅色/深色风格下的预设色值。宽泛美化在预设色内选择；用户指定非预设自定义色值时说明限制并列出合法选项，不擅自替换颜色或切换深浅风格。 | `../references/hap-domain-custom-page-spec.md` |
| **自定义页面内容与外链** | 画布页面支持通过 `patch_custom_page_components` 执行组件增删改与布局局部补丁；仅新建空页面首次填充或用户明确批准整页重做时使用 `update_custom_page` 全量写入（覆盖已有非空页面须能完整回读且字段对称无损）。外链页面（`pageType: url`）通过 `create_app_items` / `update_custom_page_config` 独立维护，不支持画布与外链互转。 | `../references/hap-domain-custom-page-spec.md` |
| **统计图表** | `update_chart` 支持页面图表（传 `customPageId`）与工作表统计图同表原地更新（**均不支持切换 `worksheetId`**）；`create_chart`/`sort_charts`/`delete_chart`/`update_chart_owner` 仅用于工作表统计图（不可指定他人为个人图表属主），复制/跨页移动用 `move_chart`。**跨表换源**按“目标表新建替代图（页面图赋新 `objectId` 并重绑/摘除 `filtersGroup` 后删旧图；表图新建核验后删旧图）”自动完成（明示禁删旧图/保原标识时直拒）。 | `../references/hap-domain-custom-page-spec.md`、`../references/hap-domain-worksheet-chart-spec.md` |
| **工作流触发器与节点** | 自动创建仅支持工作表事件、定时、日期字段、Webhook 四类触发器（动作另配关联流）；PBC/PBP 新建及出入参节点编辑、独立子流程单独新建（子流程仅支持父流程内联/原地编辑）、外部用户/组织事件触发器、流程复制及高级设置暂不支持。`approve`/`fill_in` 禁写普通主干（`fill_in` 仅支持 `approval_block` 内或已有独立审批流主干）。暂不支持节点：支付与开票、调 PBP/跳转、组织架构查询、外部用户读写邀请、微信服务号/界面推送/播报、生成打印文件/快照/已集成 API/全局变量与关注者、数据校准/聚合表查询/数组与操作明细/记录链接获取/函数计算、独立 AI 生成或知识库检索节点（区别于 `ai_agent`）、任务与日程。**含 `unreadable` 未支持节点的流程禁删任何节点及改拓扑**（仅可 `update_workflow_node` 原地改支持节点）。 | `../references/hap-domain-workflow-spec.md` |
| **支付设置** | 工作表与应用支付设置（启停、绑商户号、金额映射、支付场景）暂不支持自动配置；仅角色权限支持配置付款动作开关（`paymentActions.pay`）。 | `../references/hap-domain-role-spec.md` |
| **页面按钮、字段前端事件调用流程** | 均只复用当前应用已有封装业务流程（PBC/PBP），不代为新建或发布：页面按钮可绑草稿或已发布流程（`get_workflow_list(triggerType: "pbc")`）；字段事件仅绑已发布且启用流程（`published: true`）。 | `../references/hap-domain-custom-page-spec.md`、`../references/hap-domain-worksheet-spec.md` |
| **视图** | 表格视图「编辑列样式」（样式/对齐/列宽/单列统计）、分组标题行统计及插件视图暂不支持自动配置（`update_view` 仅支持整表 `showSummaryRow`）；首轮说明限制，引导在视图「编辑列样式」或分组标题行单元格配置（勿称平台不支持分组统计）。 | `../references/hap-domain-view-spec.md` |
| **自定义动作** | 单/多条数据源（`recordScope`）均可挂详情、行内及适用视图批量入口。`recordScope` 创建后不可原地改，切换须删动作重建并重接流程与权限；动作流严禁单独调 `delete_process`，须经 `delete_custom_action` 连带删除。 | `../references/hap-domain-custom-action-spec.md`、`../references/hap-domain-view-spec.md`、`../references/hap-domain-workflow-spec.md` |
| **AI 智能助手** | `update_chatbot` 仅改实体名称、欢迎语和预设提问（最多 5 项）；已有助手的系统提示词（Prompt）、模型、数据表/视图范围、知识库和输出等行为配置，底层直接以 `chatbotId` 作为 `workflow_id` 通过 `get_workflow_structure` + `update_workflow_node` 原地修改关联工作流中的 `ai_agent` 节点并按授权发布，**不得误判为不支持修改转人工，严禁删建助手**。 | `../references/hap-domain-chatbot-spec.md` |
| **打印模板** | 系统打印、二维码、条码模板通过各自专用 `create_*/update_*` 纯配置接口原地维护；Word/Excel 模板配置走 `update_file_print_template`，源文件新建与替换分别走 `create_file_print_template` 与 `replace_print_template_file`（保留原 `templateId`）；支持 `delete_print_template` 删除指定模板（含 cloud），但 cloud 模板的创建与内容编辑转人工处理。 | `./print-template-file.md` |
| **公开表单与外部门户** | 公开表单支持 `switch_public_form`、`update_public_form`、`update_public_form_settings`、分享卡片及链接刷新；外部门户支持 `switch_portal` 与 `patch_portal_config`（启停、注册登录、外观、协议、通知模板、讨论、资料权限与水印），**改访问地址、管理外部用户记录、默认门户角色修改、修改门户「外部用户」扩展表（`portal_*`）结构/布局及工作表新建指向门户内置「外部用户」表的关联暂不支持**（勿调 `update_worksheet` 试写）。 | `../references/hap-domain-external-portal-spec.md`、`./modify_guide.md` |
| **字段结构原地变更与动态筛选** | ① `update_worksheet` 不支持原地改字段类型或换 `Relation`/`SubTable` 目标表 `dataSource`（须先确认分批新建替代 + 迁移切换方案）；② 字段配置筛选（`relationFilter`/`resultFilter`/`searchFilters`/`cascadingTopFilter`）仅支持静态值与 `currentUser`，**不支持引用本表当前记录字段的动态右值筛选**（引导表单设计手工配置）。 | `../references/hap-domain-worksheet-spec.md` |
| **角色合并** | 平台无原子合并接口，必须按“更新目标角色权限 → 迁移成员 → 迁移已知引用 → 验证 → 确认后删除源角色”分阶段串行；存在无法自动迁移的外部或工作流引用时保留源角色并转人工处理。 | `../references/hap-domain-role-spec.md` |
| **记录数据处理** | 结构修订中承接受控初始化、确定性转换、跨表结转、旧字段值清理及明确要求的少量示例写入（受 `./safety-rules.md` 行数上限与 `triggerWorkflow: false` 约束）；**结构修订 `record_data` 不执行删记录或清表**（日常记录增删改与确认删单走 `../workflows/data.md`）。 | `../references/hap-domain-record-data-spec.md`、`../references/hap-sample-data-spec.md` |

---

## 二、 跨应用只读数据源引用边界

1. **允许范围**：仅支持在**当前目标应用**配置同组织（同一 `orgId`）其他应用的数据源引用：工作表 `Relation` 单向引用外部表（强制 `config.bidirectional: false`）、页面组件/图表引用外部表与视图、工作流配置外部表数据节点。
2. **严禁越界**：不得借引用修改外部应用结构、视图、页面、工作流或权限，不在外部表建反向关联或试写记录；独立修改其他应用时提示切换目标应用。
3. **权限与提示**：新外部数据源用 `get_app_list(orgId, permissionScope: "manage")` 或 `get_app_info(detail: "summary")` 核对 `organizationId` 一致；回包 `restrictedFields` 仅表示受对侧权限保护的属性保持原值，本表批准属性已生效即正常收口。

---

## 三、 缺失接口与异常处理原则

- 仅当实时 MCP 工具定义或读取结果证实缺少安全写接口、或全量覆盖无法完整回读保留未改配置时，标为人工事项并给出操作路径，**不得将工具缺口表述为“平台不支持”**。
- 除“自定义动作切换单/多条数据源”及“已获批统计图表跨表换源（目标表新建替代并删旧图）”外，**严禁通过删旧建新模拟缺失的更新能力**。
