# HAP 应用规划 Schema 规格指南 (1b_plan_schema)

> 同源基准：`skills/hap-app-plan-builder-spec`

本文档定义 `hap-plan.json` 的机器结构、紧凑字符串语法、`requirements` 补充要求通道与闭环硬约束。

---

## 一、 顶层 JSON 骨架与对象补充要求 (`requirements`)

```json
{
  "orgId": "来自前置检查确定的组织 ID",
  "appName": "应用名称（2~8字，严禁带系统/管理/平台/软件/后台等后缀）",
  "language": "zh-CN",
  "appIcon": "sys_ 前缀受控图标 fileName，如 sys_dashboard",
  "appColor": "官方 9 色板 HEX，如 #2196F3",
  "navLayout": "group | tree | top | card",
  "navColor": "appColor | white | gray | black",
  "enableExternalPortal": false,
  "requirements": ["可选：仅放应用级导航/设置/手册补充要求"],
  "navGroups": ["业务总览", "核心业务", "基础档案"],
  "worksheets": [],
  "customPages": [],
  "customActions": [],
  "workflows": [],
  "roles": [],
  "aiAssistants": []
}
```

### 1. 顶层属性约束
- **`orgId`**：当前组织 ID（与 MCP 工具 `orgId` 参数同名）。
- **`language`**：与当前会话锁定的语言代码一致（如 `"zh-CN"`、`"en"`、`"ja"`），下游构建子代理据此统一所有用户可见文本语言。
- **`appIcon` / `appColor`**：从 `../references/hap-icon-palette.md` 精确选取带 `sys_` 前缀的合法 `fileName` 与 9 色板 HEX 色值；`navLayout` 与 `navColor` 选型遵循 `../references/hap-domain-app-spec.md`。
- **`enableExternalPortal`**：规划了外部门户角色（`roleScope: "externalPortal"`）时必须设为 `true`。
- **`navGroups`**：完整覆盖 `worksheets`、`customPages`、`aiAssistants` 中用到的全部 `groupName`（逐字精确一致，严禁简写），决定分组创建与展示顺序。

### 2. 对象级 `requirements?: string[]` 补充要求通道与源头准入
应用顶层、`worksheets[]`、`customPages[]`、`roles[]`、`aiAssistants[]`、`workflows[]` 以及 `customActions[].actions[]` 均可携带可选的 `requirements: string[]` 数组：
- **最小必要与能力准入**：仅用于传递用户额外提出且现有字段（`fields`、`uniqueIndexes`、`relationDefaults`、`businessRulesNotes`、`views`、`intentHints`）无法表达的定制要求（如顶层 `["采用顶部导航"]`，页面 `["四张指标卡均不显示图标"]`）；常规默认设计无需写 `requirements`，当前搭建接口明确不支持的可选修饰细节不写入 `requirements`，无补充要求时省略该键；
- **跨对象配置按实际生效对象归属**：字段默认值（静态值、当前用户/当前时间）、新建表单必填与校验统一归所属工作表（如“从工作台新建需求默认带出当前用户为提出人”须在「需求」表声明 `提出人(Collaborator)` 并写入该表 `requirements`）；页面 `requirements` 仅放页内入口目标、布局、图表口径与页内联动，不放字段默认值或跨表写入；内嵌视图自身的筛选口径归所属工作表 `views` 与 `requirements`；
- **审批与通知接收人可解析来源**：逐段写明审批人与站内通知接收人的可解析来源（如本单或经某关联取目标表的具体 `Collaborator` 成员字段、部门字段负责人或已声明的内部应用角色；客户、供应商等无内部组织账号的外部对象或 `externalPortal` 角色不得自动规划发送站内通知）；周期提醒去重须由业务表状态/周期字段或提醒记录承接；
- 按实际作用对象精准归属，严禁将具体表、页面或流程的要求笼统堆在顶层 `app.requirements`。

---

## 二、 `worksheets`（工作表数组）

每个元素结构：`{ "name", "groupName", "description", "worksheetType"?, "parentWorksheet"?, "icon", "fields", "views", "uniqueIndexes"?, "relationDefaults"?, "businessRulesNotes"?, "requirements"? }`

- **`name`（去“表”后缀规范）**：使用纯粹业务实体名词（如 `客户`、`采购订单`、`中奖名单`），自动剔除口语中的“表/工作表”后缀（仅 `资产负债表`、`利润表`、`课程表` 等专有名词或用户显式强调保留时例外）。
- **`worksheetType` 与主子表双向闭环硬约束**：普通表为 `"normal"`（默认），明细子表为 `"subTable"` 且必填 `parentWorksheet`（主表名称）。**凡声明 `worksheetType: "subTable"` 的子表，其主表 `fields` 中必须 100% 包含对应的 `"子表名(SubTable:子工作表名)"` 字段，严禁出现孤立子表；且子表自身 `fields` 中严禁再重复声明回指 `parentWorksheet` 主表的 `Relation` 字段！**
- **`uniqueIndexes`（物理唯一索引，默认 `[]`）**：默认填 `[]` 不主动添加物理唯一索引，**严禁将普通查询用复合索引放入 `uniqueIndexes`**；仅当需求明确要求建立唯一索引（含明确要求的组合唯一索引）时按顺序列出本表字段名（如 `[["序号"]]`、`[["部门", "编号"]]`，单索引最多包含 1 个选择或关联类字段）。普通单字段“不允许重复”由建表阶段按字段自身 `isUnique` 落实（不进 `uniqueIndexes`；`Number`、`Date`、选项、`Concatenate` 等不支持 `isUnique`，且表单业务规则仅限本行字段比较、**严禁把跨行防重写进 `businessRulesNotes`**）。
- **`relationDefaults`（跨表初始/快照值，可选）**：选单条关联（`isMultiple: false`）后提供新建表单初始值或下单快照值（区别于实时只读 `Lookup`）时，在目标字段所属表声明 `[{"name":"联系电话","defaultValue":[{"source":"relation","relationField":"关联客户","field":"电话"}]}]`（`field` 必须填**目标工作表**字段名，兼容在 `requirements` 说明；支持给本表基础可写字段、`Collaborator` 责任人/门户账号以及另一单条 `Relation` 如“归属销售组织”赋跨表初始值）。**单据引用的主档单价、折扣率、税率等计价参数（尤其主档反向 `Rollup` 汇总本单结果时），必须在单据表声明为普通 `Currency`/`Number` 字段并通过 `relationDefaults` 快照带入（不可手改时注明只读），严禁用 `Lookup` 与主档 `Rollup` 形成跨表衍生计算死环**。
- **`icon`**：从 `../references/hap-icon-palette.md` 选取带 `sys_` 前缀的合法图标，同组内避免雷同。
- **`businessRulesNotes`**：字符串数组，用“意图 + 举例”的自然语言描述显隐、只读、条件赋值、**本行字段间对比校验**（如“结束时间不早于开始时间”，逐行判断归明细表，需外表值时先在本表规划取值字段）或终态锁定规则。**与动态默认值严格去重**：无条件“选单条关联带出可编辑初始值”已由 `relationDefaults` / `defaultValue(source="relation")` 承接，**严禁再重复写入 `businessRulesNotes`**；仅条件触发赋值、配合 `readonly` 强锁定防篡改或字段默认值不支持的交互才规划 `rcid` 赋值规则。

### 1. `fields` 紧凑字符串语法
系统默认字段（创建时间/创建人/最近修改时间/修改人）严禁写入 `fields`。**单行与多行纯文本字段统一使用 `Text`（建表时通过 `config.textMode: "singleLine" | "multiLine"` 区分，绝对禁止编造不存在的 `Textarea`、`LongText` 或 `MultilineText`！），带图文排版使用 `RichText`**。专属业务语义必须使用 `PhoneNumber`、`Email`、`Currency`、`Collaborator`（**站内通知收件人、审批人、“本人/当前用户”归属筛选所用人员字段及外部门户登录账号字段必须使用 `Collaborator`，严禁降级为 `Text` 或在下游需按归属隔离的单据表中改写为 `Lookup`**）、`Department`、`Region`、`Location`、`AutoNumber`、`Signature`、`Barcode`，严禁降级为 `Text`/`Number`。
1. **选项字段**：`"状态(SingleSelect:待处理/进行中/已完成)"`（支持 `SingleSelect` / `MultipleSelect` / `Dropdown`，选项以 `/` 分隔）。
2. **跨表关联三态单边声明铁律**：`"字段名(Relation:目标表名:single|multiple:uni|bi|reverse)"`：
   - `:uni`（单向引用）：本表建选择框，目标表不生反向字段（用于选字典、仓库、商品主数据）；
   - `:bi`（双向主创建端）：仅由单边主动发起（`bidirectional: true`），服务端自动在对端生成反向 Tab 表格；**1:N 主从关系必须由 N 端从属表（`single` 单条端，尤其是需要 `Lookup` 的一端）主动声明 `:bi`**（如 `借阅记录` 写 `"关联图书(Relation:图书:single:bi)"`，`销售订单` 写 `"所属客户(Relation:客户:single:bi)"`）；
   - `:reverse`（双向反向承接端）：**对端工作表必须声明指回本表的对应 `:bi` 关联（严禁用 `:uni` 配对或无配对 `:bi`）**；1 端主表/聚合表（`multiple` 多条端）如需透视标 `:reverse`（如 `图书` 写 `"借阅记录(Relation:借阅记录:multiple:reverse)"`），建表引擎自动跳过 API 调用，**严禁双边重复声明 `:bi`，也严禁在 `:reverse` 端挂 `Lookup`**。
3. **自关联与子表**：自关联 `"上级部门(selfRelation)"`；子表挂载 `"采购明细(SubTable:采购明细)"`。
4. **衍生计算字段**：主子表或多条关联主表必配 1～2 个汇总 `"总金额(Rollup:采购明细.金额.sum)"`（`sum/count/avg/max/min`）；按需配置他表字段 `"参考单价(Lookup:关联商品.销售单价)"`（**新建关系时由使用 `Lookup` 的单条端声明 `:bi` 或 `:uni`，使用同批关联别名创建 `Lookup`**）；简单数值四则运算使用 `"金额小计(Formula)"`、**含条件判断/判空或函数表达式的计算与条件拼接（如阶梯折扣 `IF(...)`、空值分支拼接 `IF(ISBLANK(...), ..., CONCAT(...))`）必须使用 `"客户折扣率(FunctionFormula)"`（严禁写为 `Formula` 或 `Concatenate`）**、日期差值/加减使用 `"剩余天数(DateFormula)"`、业务单据无条件纯文本组合标题推荐 `"单据全称(Concatenate)"`（需拼接他表名称时，在本表规划开启存储 `storeData: true` 的标量 `Lookup` 供表达式引用，严禁直接引用关联字段；`Formula` / `FunctionFormula` / `DateFormula` / `Concatenate` 括号内仅写类型名，具体计算表达式与单位写入该表 `requirements`，无需去翻阅构建脚本源码）。
5. **字段丰富度**：主数据表 ≥ 15 个、业务单据表 ≥ 12 个、过程流水表 ≥ 8 个、子表 ≥ 3 个，覆盖主标识、核心属性、状态分类、时间、责任人、数量金额、说明凭证、计算衍生 8 个维度。

### 2. `views` 紧凑字符串语法
格式 `"视图名(Type)"`，`Type` ∈ `Table | Kanban | Calendar | Gantt | Gallery | Detail | Hierarchy | Map | Resource`，所依赖分组/日期/自关联/定位字段必须在 `fields` 中真实存在。

---

## 三、 `customPages`、`customActions`、`workflows`、`roles`、`aiAssistants`

1. **`customPages`（自定义页面数组）**：
   - 公共属性：`name`、`groupName`、`type`（`"dashboard"` 或 `"workspace"`）、`description`、`icon`（从 `../references/hap-icon-palette.md` 选取带 `sys_` 前缀的合法图标，如 `"sys_control-panel_traffic"`、`"sys_hr_workbench"`）、`requirements`?。
   - `type: "dashboard"` 必填 `charts`（紧凑格式 `"名称(chartType)"`，建议 6～10 项：1 个 `"全局筛选(FiltersGroup:维度1,维度2)"` + 4～6 个 `numberChart` + 趋势/占比/排行图 + `pivotTable`，图表类型严格使用小驼峰标准 MCP `chartType`）。
   - `type: "workspace"` 必填 `components`（紧凑格式 `"名称(Type)"`，`Type` ∈ `Button | View | Text | Carousel | Section`）；新建应用若没有对应的已发布且启用的封装业务流程（PBP），页面按钮按实际操作规划新建记录或打开待处理视图等入口（需要执行审批等动作时，由相应业务流程或工作表自定义动作承接）；有实际展示需求和可用内容时才规划 `Carousel`（并在 `description` 写明面向整页还是特定业务区），明确需要跨组件联动筛选时在页面 `requirements` 写明筛选条件与受影响组件。**工作台视图声明闭环**：`workspace` 中规划的每个 `View` 组件及打开指定视图的 `Button`，必须在对应源工作表的 `views` 中显式声明同名或语义一一对应的视图（尤其是「我的XX」「待我处理」「本供应商XX」等归属隔离视图，源表 `fields` 须配套支撑归属筛选的 `Collaborator` 成员字段，外部协作场景须规划对应门户账号成员字段），严禁只在工作台写 `View` 而在源表漏声明视图。
   - 可选 `viewBindings` 用于明确 View 组件到工作表与视图的绑定，例如 `{"待出库": {"worksheet": "出库单", "view": "待出库"}}`；键为 `components` 中的组件名称，两个值必须逐字匹配已规划对象。此映射兼容旧方案：缺省时根据已确认的方案和真实视图语义解析，不新增必填键。
   - 页面 `requirements` 写明待办组件引用的目标工作表与视图，以及每个图表的数据源、指标、聚合、维度与时间范围；被引用视图的具体筛选口径与定义归属对应工作表的 `views` 与 `requirements`，不能将不同语义映射为同一个无筛选视图或同一指标。旧方案缺少该信息时从已确认总览和字段、视图语义推导，无法确定的标记缺口，不新增固定确认门禁。
2. **`customActions`（按工作表分组的自定义动作数组）**：
   - 元素结构：`{ "worksheet": "工作表名", "requirements"?, "actions": [{ "name", "description", "type", "runWorkflowAfterSubmit"?, "targetWorksheet"?, "relateFieldName"?, "enableCondition"?, "intentHints"?, "requirements"? }] }`。
   - 每个动作在已有 `enableCondition`、`intentHints` 或 `requirements` 中明确执行角色、可执行状态、成功结果及失败/重复执行边界；审批发起、审批结果与库存执行分开表述，不把共同模板机械套用到所有动作。已有方案字段保持兼容，不因补全新增强制协议键。
   - 遇到库存过账等跨表写入，在上述字段中写明业务唯一键、余额来源和重复提交的处理。按实际需求决定是否需要并发扣减保护，结合当前平台能力核实实现。能力尚未查实时，继续设计与其独立的审批、记录和页面。使用角色审批时记录角色及其适用单据，供角色和工作流步骤共用。
   - **三类 `type` 人工输入边界铁律（严禁选错类型！）**：
     - `"createRelatedRecord"`：**操作需收集人工输入并在另一张表新增记录**（如在 `图书` 点「发起借阅」填读者与应还日期新建 `借阅记录`，或在 `借阅记录` 点「登记异常」新建 `异常赔偿`）。必填 `targetWorksheet` 与源表 `fields` 中**已显式声明**的 `relateFieldName`（指向 `targetWorksheet` 的 `Relation` 字段名；若源表尚未声明该关联字段，必须先在源表 `fields` 补上该 `Relation` 字段！）；提交后需自动改状态/扣库存则设 `runWorkflowAfterSubmit: true` 并配 `intentHints`。
     - `"updateCurrentRecord"`：**操作需收集人工输入以更新当前记录字段**（如在 `借阅记录` 点「申请续借」输入新应还日期与续借原因）。当前表 `fields` 中必须真实存在对应可写承接字段（人工填写增量、流程回写累计值时必须在表 `fields` 中分别声明两个字段，如「本次到货数量」和「已到料数量」），并在动作 `requirements` 中指明待填字段名；提交后需自动流转则设 `runWorkflowAfterSubmit: true` 并配 `intentHints`。
     - `"triggerWorkflow"`：**仅限 100% 零人工输入的一键自动操作**（点击后不弹任何表单，仅依赖当前记录已有字段、`triggerUser` 与当前系统时间即可完成，如「确认归还」「提交审批」）。必填 `intentHints: [{ "label": "..." }]`，严禁将需要点击人现场输入读者、日期、金额、原因或类型的动作设为 `"triggerWorkflow"`！
3. **`workflows`（系统自动化工作流数组）**：
   - 元素结构：`{ "name", "description", "trigger": { "type": "worksheet_event | schedule | date_field", "source": "工作表名或空串", "label": "触发条件描述" }, "intentHints": [{ "label": "..." }], "requirements"? }`（注：按钮动作流写在 `customActions` 中，不放入 `workflows`）。
   - **严禁与按钮动作流重复更新同一状态**：若某项业务流转已通过 `customActions` 中的按钮（如 `createRelatedRecord` 或 `updateCurrentRecord` 开启 `runWorkflowAfterSubmit: true`）完成主单据状态更新（如点击「登记完成」新建执行记录后将计划更新为“已完成”），**严禁在 `workflows` 中再重复规划一条监听该明细表新增事件去更新同一个主单据状态的系统工作流**，保持状态更新责任单一清晰。
4. **`roles`（角色权限数组）**：
   - 元素结构：`{ "name", "description", "roleScope": "general | externalPortal", "permissions": ["名称(worksheet)", "名称(customPage)", "名称(aiAssistant)"], "requirements"? }`。
   - 在 `requirements` 记录角色对各表的实际业务操作、数据范围、允许动作、必要的关联表/子表/视图访问以及系统维护字段的保护要求。**按人/按外部门户归属鉴权设计衔接（严禁用 `Lookup` 充当权限归属字段！）**：需要“仅查看和处理本人/本企业记录”（`recordDataScope: 20`）时，在对应业务表必须显式声明独立可写的 `Collaborator` 成员字段（建表设 `userPermission: 2` 拥有者权限，外部门户登录账号另设 `usertype: "2"`）；**跨表按所属站点/项目负责人或关联客户/供应商外部门户账号隔离下游单据表（如订单、发货、对账、退换货、客诉）时，下游单据表同样必须声明为独立 `Collaborator` 字段并通过 `relationDefaults`（或业务规则 `rcid`）从主档自动带出，绝对禁止在下游单据表写成 `Lookup:关联客户.门户账号`（`Lookup` 无 `userPermission` 属性，会导致 `recordDataScope: 20` 权限隔离失效）**。
5. **`aiAssistants`（AI 智能助手数组）**：
   - 元素结构：`{ "name", "groupName", "description", "icon": "sys_virtual-assistant_office", "requirements"? }`（`icon` 必须带 `sys_` 前缀）。

---

## 四、 落盘前闭环自检清单

1. `navGroups` 100% 逐字覆盖所有工作表、自定义页面与 AI 助手的 `groupName`；所有 `icon` 均带合法 `sys_` 前缀；
2. 所有 `worksheetType: "subTable"` 子表均在 `parentWorksheet` 主表 `fields` 中有唯一对应的 `SubTable` 字段及至少 1 个 `Rollup` 字段；
3. 跨表关联严格遵守 `:bi` 单边发起、对端 `:reverse`（且每个 `:reverse` 在对端表均有配对 `:bi`）、字典 `:uni`，零双边重复 `:bi`；工作台引用的视图与归属成员字段均已在源工作表显式声明；
4. **自定义动作输入入口闭环**：逐个检查 `customActions`——凡需人工输入信息的动作严禁用 `triggerWorkflow`；`createRelatedRecord` 的 `relateFieldName` 在源表 `fields` 中真实存在且指向 `targetWorksheet`；`updateCurrentRecord` 待填字段在当前表 `fields` 中真实存在；严禁出现「审批通过/审批驳回」按钮；
5. 所有 `triggerWorkflow` 及 `runWorkflowAfterSubmit: true` 的动作均包含完整的 `intentHints`。
