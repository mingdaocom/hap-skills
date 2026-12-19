#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_runtime.py
HAP App Copilot 报告驱动型薄控制面运行时引擎 (Report-Driven Build Runtime).

对齐 MDAgentService build-app-agent 最新全链路架构：
- 阶段 1 (step1): 创建应用、导航分组与自定义页面空壳 -> app_created
- 阶段 1.5 (app_created -> step2a_done -> worksheets_created):
  Step 1b(后台使用手册) + Step 2a(基础表与字段并发，产出 relationLayout 与 fieldOptionsContext)
  -> Step 2b(按 relationLayout 预留行号回填跨表关联与衍生字段)
- 阶段 2 (worksheets_created -> fields_refreshed):
  Step 3(单表结构采集 + 自定义动作 + 视图 + 四类业务规则) + Step 4a(AI助手实体创建)
  -> 自动触发 merge_worksheet_context.py 执行 10 项强校验合并
- 阶段 3 (fields_refreshed -> config_completed):
  Step 4b(AI助手关联工作流 ai_agent 节点配置发布) + Step 5(后台示例数据) + Step 6(页面组装与 summary 校正)
  + Step 7(应用项智能排序) + Step 8(单角色精细权限并发) + Step 9a/9b(单条系统流/动作流节点蓝图并发设计)
- 阶段 4 (config_completed -> completed):
  Step 10(单条系统流创建校验发布) + Step 11(单个动作流按 worksheet::action 精确匹配 processId 注入发布)
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from merge_worksheet_context import merge_and_validate_worksheet_context

SYSTEM_WORKFLOW_TOOLS = [
    "get_role_list",
    "find_member",
    "find_department",
    "get_current_user",
    "get_app_ai_models",
    "get_worksheet_field",
    "get_worksheet_structure",
    "create_process",
    "get_workflow_structure",
    "get_workflow_node",
    "get_workflow_variables",
    "update_workflow_node",
    "update_workflow_variables",
    "batch_create_process_nodes",
    "batch_delete_process_nodes",
    "validate_process",
    "publish_process",
    "get_sms_signatures",
]

ACTION_WORKFLOW_TOOLS = [t for t in SYSTEM_WORKFLOW_TOOLS if t != "create_process"] + [
    "get_custom_action_list",
    "update_custom_action",
]


def load_json(filepath: str) -> Any:
    if not os.path.exists(filepath):
        return None
    with open(filepath, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except Exception:
            return None


def load_text(filepath: str) -> str:
    if not os.path.exists(filepath):
        return ""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def save_json(filepath: str, data: Any):
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def normalize_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in str(name)).strip("_")


def canonical_stage(stage: str) -> str:
    groups = {
        "step1": ("", "initial"),
        "app_created": ("step2a",),
        "step2a_done": ("step2b",),
        "worksheets_created": ("phase2_single_table",),
        "fields_refreshed": ("phase3_configs", "page_shells_created", "phase3"),
        "config_completed": ("phase4_deploy",),
    }
    return next((name for name, aliases in groups.items() if stage in aliases), stage)


def get_skill_root() -> str:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(script_dir, ".."))


def require_run(app_dir: str) -> Dict[str, Any]:
    """所有运行命令复用同一环境和批次，不从缺失配置猜测环境。"""
    data = load_json(os.path.join(app_dir, ".build", "run.json"))
    if not isinstance(data, dict) or any(
        not isinstance(data.get(key), str) or not data[key].strip()
        for key in ("runId", "mcpServer")
    ):
        raise ValueError("缺少有效 runId 或 mcpServer；新工程须用已选环境 init，历史工程须核对并恢复原 run.json，禁止换批次重放。")
    return data


def unique_task_paths(app_dir: str, tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """兼容既有无冲突编号；新冲突按原始身份区分，旧歧义产物不自动迁移。"""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    registry = load_json(os.path.join(app_dir, ".build", "dispatch-registry.json")) or {}

    def has_history(task_id: str) -> bool:
        return task_id in registry or any(os.path.exists(os.path.join(app_dir, ".build", folder, task_id + ".json"))
                                         for folder in ("receipts", "task-context"))

    for task in tasks:
        groups.setdefault(task["taskId"], []).append(task)
    for old_id, group in groups.items():
        if len(group) > 1 and has_history(old_id):
            raise ValueError(f"历史任务编号冲突：{old_id}；请先核对对应对象和既有回执，禁止覆盖或重新派发。")
        identities = set()
        for task in group:
            action = task.get("planSlice", {}).get("actionWorkflow", {})
            identity = json.dumps([task["step"], task["target"].get("type"),
                                   task["target"].get("name"), action.get("worksheet"), action.get("name")],
                                  ensure_ascii=False)
            if identity in identities:
                raise ValueError(f"重复任务目标：{old_id}；请消除方案中的重复对象。")
            identities.add(identity)
            new_id = old_id + "--" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
            if len(group) > 1 or has_history(new_id):
                task["taskId"] = new_id
                for key in ("receiptPath", "taskContextPath"):
                    task[key] = os.path.join(os.path.dirname(task[key]), new_id + ".json")
    for key in ("taskId", "receiptPath", "taskContextPath"):
        values = [t[key].casefold() for t in tasks]
        if len(values) != len(set(values)):
            raise ValueError(f"任务 {key} 存在文件名冲突；未写入任务文件，请先区分目标名称。")
    return tasks


def is_task_succeeded(receipt_path: str, expected_task_id: str, current_run_id: str = "", expected_agent_id: str = "") -> bool:
    if not os.path.exists(receipt_path):
        return False
    data = load_json(receipt_path)
    if not isinstance(data, dict):
        return False
    if data.get("taskId") != expected_task_id:
        return False
    if data.get("status") != "succeeded":
        return False

    receipt_run_id = data.get("runId")
    if not isinstance(current_run_id, str) or not current_run_id.strip() or receipt_run_id != current_run_id:
        return False

    executor = data.get("executor", {})
    if not isinstance(executor, dict) or executor.get("kind") not in {"subagent", "reconciled"}:
        return False

    agent_id = executor.get("agentId")
    if not isinstance(agent_id, str) or not agent_id.strip():
        return False

    verification = data.get("verification", {})
    if not isinstance(verification, dict) or verification.get("passed") is not True:
        return False
    evidence = verification.get("evidence", [])
    if not isinstance(evidence, list) or len(evidence) == 0:
        return False

    return True


def receipt_version(receipt_path: str) -> str:
    """识别派发续作前的旧回执；同内容的新失败回执也按新结果处理。"""
    with open(receipt_path, "rb") as file_obj:
        content = file_obj.read()
        modified = os.fstat(file_obj.fileno()).st_mtime_ns
    return hashlib.sha256(content + str(modified).encode()).hexdigest()


_PURE_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_SYSTEM_FIELD_IDS = {"rowid", "ownerid", "caid", "ctime", "utime", "uaid"}


def _invalid_hap_id_reason(val: Any) -> Optional[str]:
    """检测明显损坏的 HAP 对象 ID：未替换占位符（<...> / ...）或被截断/多抄的纯 hex ObjectId（长度 >= 12 且 != 24）。"""
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or s in _SYSTEM_FIELD_IDS or s == "selfRelation":
        return None
    if ("<" in s and ">" in s) or "..." in s or "…" in s:
        return f"包含未替换占位符或省略号（{s}）"
    if _PURE_HEX_RE.match(s) and len(s) >= 12 and len(s) != 24:
        return f"疑似截断的 24 位 ID（当前 {len(s)} 位：{s}）"
    return None


def _receipt_integrity_error(receipt: Dict[str, Any], task_id: str) -> Optional[str]:
    """对 succeeded 回执执行确定性底线校验：1) 拦截截断/占位符 ID；2) Step 3 至少包含 1 个已创建的真实视图（reconciled 特批逃生口跳过视图计数）。"""
    outputs = receipt.get("outputs") if isinstance(receipt.get("outputs"), dict) else {}
    executor = receipt.get("executor") if isinstance(receipt.get("executor"), dict) else {}
    is_reconciled = executor.get("kind") == "reconciled"

    bad_ids: List[str] = []

    def check_id(label: str, val: Any):
        reason = _invalid_hap_id_reason(val)
        if reason:
            bad_ids.append(f"{label}: {reason}")

    for key in ("appId", "worksheetId", "pageId", "roleId", "chatbotId", "processId", "workflowId"):
        if key in outputs:
            check_id(key, outputs.get(key))
    for map_key in ("sectionIdByName", "customPageIdByName", "viewIdByName", "actionIdByName",
                    "actionProcessIdByKey", "roleIdByName", "chatbotIdByName"):
        mapping = outputs.get(map_key)
        if isinstance(mapping, dict):
            for k, v in mapping.items():
                check_id(f"{map_key}[{k}]", v)
    for list_key, id_keys in (
        ("fields", ("id",)),
        ("views", ("id",)),
        ("actions", ("id", "processId", "workflowId")),
        ("completedWorksheets", ("worksheetId",)),
    ):
        items = outputs.get(list_key)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict):
                    item_name = item.get("name") or item.get("worksheetName") or str(idx)
                    for ik in id_keys:
                        if ik in item:
                            check_id(f"{list_key}[{item_name}].{ik}", item.get(ik))
    if bad_ids:
        return f"回执包含非法/截断 ID（{'；'.join(bad_ids[:3])}）；请核对真实 24 位 ID 后修正或执行 reset-task。"

    step = str(receipt.get("step") or (task_id.split("-", 1)[0][4:] if task_id.startswith("step") else ""))
    if step == "3" and not is_reconciled:
        views_list = [v for v in (outputs.get("views") or []) if isinstance(v, dict) and (v.get("id") or v.get("viewId"))]
        view_map = {k: v for k, v in (outputs.get("viewIdByName") or {}).items() if isinstance(v, str) and v.strip()}
        if not views_list and not view_map:
            return "Step 3 回执未包含任何已创建的真实视图（outputs.views / outputs.viewIdByName 为空）；请补建至少 1 个视图或通过 resolve-task 说明。"
    return None


def _group_receipt_missing_worksheets(receipt: Dict[str, Any], expected_target: Optional[Dict[str, Any]]) -> Optional[str]:
    """校验 Step 2b 分组任务成功回执是否完整覆盖本组全部目标工作表。"""
    if not isinstance(expected_target, dict) or expected_target.get("type") != "worksheet_group":
        return None
    expected_ws = [w for w in (expected_target.get("worksheets") or []) if isinstance(w, str) and w]
    if not expected_ws:
        return None
    outputs = receipt.get("outputs") if isinstance(receipt.get("outputs"), dict) else {}
    completed_raw = outputs.get("completedWorksheets")
    done_names = set()
    if isinstance(completed_raw, list):
        for item in completed_raw:
            if isinstance(item, str) and item.strip():
                done_names.add(item.strip())
            elif isinstance(item, dict):
                wn = item.get("worksheetName") or item.get("name")
                if isinstance(wn, str) and wn.strip():
                    done_names.add(wn.strip())
    elif len(expected_ws) == 1:
        single_name = outputs.get("worksheetName") or outputs.get("name")
        if isinstance(single_name, str) and single_name.strip() == expected_ws[0]:
            done_names.add(expected_ws[0])
    if not done_names:
        return "分组关联回执缺少 outputs.completedWorksheets 明细；请核实本组各表回填结果。"
    missing = [w for w in expected_ws if w not in done_names]
    if missing:
        return f"分组关联回执未覆盖本组全部目标工作表（缺失：{'、'.join(missing)}）；请补齐剩余工作表。"
    return None


def task_state(
    receipt_path: str,
    task_id: str,
    run_id: str,
    dispatch: Dict[str, Any],
    expected_target: Optional[Dict[str, Any]] = None,
):
    """回执优先于旧派发状态；不校验外部登记 agentId 字符串相等，避免宿主异步会话 ID 天然不一致导致死锁。"""
    if not os.path.exists(receipt_path):
        return dispatch.get("status", "planned"), ""
    try:
        receipt = load_json(receipt_path)
        if (not isinstance(receipt, dict) or receipt.get("runId") != run_id
                or receipt.get("taskId") != task_id):
            return "blocked", "回执归属或格式无效；核对原运行与线上结果后恢复或执行 reset-task。"
        if receipt.get("status") == "succeeded":
            if is_task_succeeded(receipt_path, task_id, run_id):
                grp_err = _group_receipt_missing_worksheets(receipt, expected_target)
                if grp_err:
                    return "blocked", grp_err
                int_err = _receipt_integrity_error(receipt, task_id)
                if int_err:
                    return "blocked", int_err
                return "succeeded", ""
            return "blocked", "成功回执缺少有效执行者或验证证据；核实结果，不重复创建。"
        # 续作已派发，保留的旧失败回执不能把新执行器再次放入待派发列表。
        if (dispatch.get("status") == "running" and dispatch.get("resumeReceiptVersion")
                == receipt_version(receipt_path)):
            return "running", ""
        executor = receipt.get("executor") or {}
        if (not isinstance(executor, dict) or executor.get("kind") not in {"subagent", "reconciled"}
                or not isinstance(executor.get("agentId"), str) or not executor.get("agentId").strip()):
            return "blocked", "回执缺少有效 subagent 执行者标识；先核对实际执行结果。"
        status = receipt.get("status")
        if isinstance(status, str) and status in {"failed", "running"}:
            return status, str(receipt.get("issues") or "")
        return "blocked", f"任务回执状态为 {status}；核实未完成部分后续作。"
    except OSError as exc:
        return "blocked", f"暂无法读取回执：{exc}"


def extract_action_workflows(plan: Dict[str, Any], context: Dict[str, Any]) -> List[Dict[str, Any]]:
    """提取需要设计并部署工作流的自定义动作（按 worksheet::action 复合键去重，保留跨表同名按钮）"""
    action_wfs: List[Dict[str, Any]] = []
    seen_keys = set()
    ws_id_by_name = context.get("worksheetIdByName", {})
    proc_id_by_key = context.get("actionProcessIdByKey", {})

    def add_action_item(ws_name: str, act: Dict[str, Any], force_wf: bool = False):
        act_name = act.get("name") or act.get("actionName", "")
        if not act_name:
            return
        comp_key = f"{ws_name}::{act_name}"
        act_type = str(act.get("type") or act.get("clickType", "")).lower()
        is_wf = (
            force_wf
            or act_type in ("triggerworkflow", "workflow", "2")
            or act.get("actionType") == 2
            or act.get("runWorkflowAfterSubmit") is True
            or bool(act.get("processId"))
            or bool(act.get("workflowId"))
            or bool(proc_id_by_key.get(comp_key))
        )
        if not is_wf:
            return
        if comp_key in seen_keys:
            return
        seen_keys.add(comp_key)
        action_wfs.append({
            "key": comp_key,
            "worksheet": ws_name,
            "worksheetName": ws_name,
            "worksheetId": ws_id_by_name.get(ws_name, ""),
            "name": act_name,
            "actionName": act_name,
            "type": act.get("type", "triggerWorkflow"),
            "runWorkflowAfterSubmit": bool(act.get("runWorkflowAfterSubmit", False)),
            "targetWorksheet": act.get("targetWorksheet", ""),
            "relateFieldName": act.get("relateFieldName", ""),
            "enableCondition": act.get("enableCondition", ""),
            "description": act.get("description", ""),
            "intentHints": act.get("intentHints", []),
            "requirements": act.get("requirements", []),
            **{k: act[k] for k in ("enabled", "status") if k in act},
            "processId": act.get("processId") or act.get("workflowId") or proc_id_by_key.get(comp_key, ""),
        })

    # 1. 从 worksheets 内嵌 customActions 提取
    for ws in plan.get("worksheets", []) or []:
        if not isinstance(ws, dict):
            continue
        ws_name = ws.get("name", "")
        for act in (ws.get("customActions") or ws.get("worksheetCustomActions") or []):
            if isinstance(act, dict):
                add_action_item(ws_name, act)

    # 2. 从顶层 customActions 数组提取 (MDAgentService 标准格式)
    for item in (plan.get("customActions") or plan.get("worksheetCustomActions") or []):
        if not isinstance(item, dict):
            continue
        ws_name = item.get("worksheet", "")
        ws_reqs = item.get("requirements", [])
        for act in item.get("actions", []) or []:
            if isinstance(act, dict):
                merged = dict(act)
                if ws_reqs and not merged.get("requirements"):
                    merged["requirements"] = ws_reqs
                add_action_item(ws_name, merged)

    # 3. 兼容旧版平铺 customActionWorkflows
    for wf in (plan.get("customActionWorkflows") or context.get("customActionWorkflows") or []):
        if isinstance(wf, dict):
            ws_name = wf.get("worksheet") or wf.get("worksheetName", "")
            add_action_item(ws_name, wf, force_wf=True)

    return action_wfs


MAX_RELATION_GROUP_SIZE = 5
STEP2B_FORMULA_KINDS = ("Formula", "DateFormula", "FunctionFormula", "Concatenate")
STEP2B_FORMULA_PREFIXES = tuple(f"{k}:" for k in STEP2B_FORMULA_KINDS)
FORMULA_FUNCTION_REF = "references/hap-domain-formula-function-spec.md"


def _has_formula_function_signal(*payloads: Any) -> bool:
    """检查工作表规划或字段配置是否涉及 FunctionFormula、动态公式默认值或函数计算特征。"""
    for payload in payloads:
        if not payload:
            continue
        dumped = json.dumps(payload, ensure_ascii=False).lower()
        if any(k in dumped for k in ("functionformula", "formulafunc", "函数计算", "dynamicdefault", "(53)", ":53")):
            return True
    return False


def _split_compact_field(field_str: str) -> Tuple[str, str]:
    """从紧凑字段字符串末尾按平衡括号拆分 (字段名, 类型规格)，保留字段名内部合法括号（如 '金额(元)(Currency)'）。"""
    s = field_str.strip()
    if not s.endswith(")") or "(" not in s:
        if "(" not in s:
            return s, ""
        fname, spec = s.split("(", 1)
        return fname.strip(), spec.rstrip(")").strip()
    depth = 0
    for idx in range(len(s) - 1, -1, -1):
        ch = s[idx]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth -= 1
            if depth == 0:
                return s[:idx].strip(), s[idx + 1 : -1].strip()
    fname, spec = s.split("(", 1)
    return fname.strip(), spec.rstrip(")").strip()


def _parse_relation_direction(spec: str) -> Tuple[str, str]:
    """解析 Relation:目标表名[:single|multiple][:uni|bi|reverse]（兼容省略基数的双段简写）。"""
    parts = [p.strip() for p in spec.split(":") if p.strip()]
    target = parts[0] if parts else ""
    direction = ""
    if len(parts) >= 2 and parts[-1].lower() in ("uni", "bi", "reverse"):
        direction = parts[-1].lower()
    elif len(parts) >= 3:
        direction = parts[2].lower()
    return target, direction


def _merge_relation_defaults(plan_defs: Any, receipt_defs: Any) -> List[Dict[str, Any]]:
    """合并 Plan worksheets[].relationDefaults（键名 name/field）与 Step 2a 回执 outputs.relationDefaults（同接收字段以回执为准）。"""
    merged: List[Dict[str, Any]] = []
    idx_by_name: Dict[str, int] = {}
    for source in (plan_defs, receipt_defs):
        if not isinstance(source, list):
            continue
        for entry in source:
            if not isinstance(entry, dict):
                continue
            fname = str(entry.get("field") or entry.get("name") or "").strip()
            dv = entry.get("defaultValue")
            if not fname or not isinstance(dv, list) or not dv:
                continue
            normalized = dict(entry)
            normalized["field"] = fname
            normalized["name"] = fname
            if fname in idx_by_name:
                merged[idx_by_name[fname]] = normalized
            else:
                idx_by_name[fname] = len(merged)
                merged.append(normalized)
    return merged


def _worksheet_needs_step2b(
    ws: Dict[str, Any],
    rel_layout: Optional[List[Any]] = None,
    rel_defaults: Optional[List[Any]] = None,
) -> bool:
    """判定工作表是否真正需要在 Step 2b 发起 API 写入；自动剔除仅含 :reverse 被动关联且无衍生字段/默认值回绑/唯一索引/requirements 的空表。"""
    if rel_layout:
        return True
    if rel_defaults or ws.get("relationDefaults"):
        return True
    if ws.get("uniqueIndexes"):
        return True
    if ws.get("requirements"):
        return True
    for f in (ws.get("fields") or ws.get("customFields") or []):
        if not isinstance(f, str):
            continue
        if any(kw in f for kw in ("(SubTable:", "(Rollup:", "(Lookup:")):
            return True
        if "(Relation:" in f:
            _, spec = _split_compact_field(f)
            rel_body = spec[len("Relation:"):] if spec.startswith("Relation:") else f.split("(Relation:", 1)[1].rstrip(")")
            _, direction = _parse_relation_direction(rel_body)
            if direction != "reverse":
                return True
    return False


def _extract_step2b_worksheet_meta(
    ws: Dict[str, Any],
    rel_layout: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """从工作表 Plan 字段声明与 Step 2a relationLayout 中提取确定性的跨表关联、子表与衍生字段依赖元数据。"""
    active_rels: Dict[str, Tuple[str, bool]] = {}
    active_rel_by_alias: Dict[str, Tuple[str, bool]] = {}
    reverse_rels: Dict[str, str] = {}
    subtables: Dict[str, str] = {}
    subtable_by_alias: Dict[str, str] = {}
    step2b_field_names: set = set()
    rel_layout_alias_by_name: Dict[str, str] = {}
    derived_by_name: Dict[str, Dict[str, str]] = {}
    derived_extra: List[Dict[str, str]] = []

    for f in (ws.get("fields") or ws.get("customFields") or []):
        if not isinstance(f, str) or "(" not in f:
            continue
        fname, spec = _split_compact_field(f)
        if spec.startswith("Relation:"):
            target, direction = _parse_relation_direction(spec[len("Relation:"):])
            if not target:
                continue
            if direction == "reverse":
                reverse_rels[fname] = target
            else:
                active_rels[fname] = (target, direction == "bi")
                if fname:
                    step2b_field_names.add(fname)
        elif spec.startswith("SubTable:"):
            target = spec[len("SubTable:"):].split(":", 1)[0].strip()
            if target:
                subtables[fname] = target
                if fname:
                    step2b_field_names.add(fname)
        elif spec.startswith("Rollup:"):
            segs = [s.strip() for s in spec[len("Rollup:"):].split(".") if s.strip()]
            rel_ref = segs[0] if segs else ""
            src_field = segs[1] if len(segs) >= 3 else (
                segs[1] if len(segs) == 2 and segs[1].lower() not in ("count", "sum", "avg", "max", "min") else ""
            )
            entry = {"kind": "Rollup", "name": fname, "relRef": rel_ref, "targetHint": "", "sourceField": src_field}
            if fname:
                step2b_field_names.add(fname)
                derived_by_name[fname] = entry
            else:
                derived_extra.append(entry)
        elif spec.startswith("Lookup:"):
            segs = [s.strip() for s in spec[len("Lookup:"):].split(".") if s.strip()]
            rel_ref = segs[0] if segs else ""
            src_field = segs[1] if len(segs) >= 2 else ""
            entry = {"kind": "Lookup", "name": fname, "relRef": rel_ref, "targetHint": "", "sourceField": src_field}
            if fname:
                step2b_field_names.add(fname)
                derived_by_name[fname] = entry
            else:
                derived_extra.append(entry)
        elif spec in STEP2B_FORMULA_KINDS or spec.startswith(STEP2B_FORMULA_PREFIXES):
            # 若已有 Pass 1 回执的 rel_layout，则仅 rel_layout 里的公式属于 Step 2b（避免 Pass 1 已建本地公式如「小计金额」误触发上游 preRead）
            if fname and not rel_layout:
                step2b_field_names.add(fname)

    for item in rel_layout or []:
        if not isinstance(item, dict):
            continue
        ftype = str(item.get("fieldType") or item.get("type") or "").strip()
        fname = str(item.get("name") or "").strip()
        alias = str(item.get("alias") or "").strip()
        target = str(item.get("targetWorksheet") or "").strip()
        if fname:
            step2b_field_names.add(fname)
            if alias:
                rel_layout_alias_by_name[fname] = alias
        if alias:
            step2b_field_names.add(alias)
        if ftype == "Relation" and target:
            is_bi = bool(item.get("bidirectional"))
            if fname:
                active_rels[fname] = (target, is_bi)
            if alias:
                active_rel_by_alias[alias] = (target, is_bi)
        elif ftype == "SubTable" and target:
            if fname:
                subtables[fname] = target
            if alias:
                subtable_by_alias[alias] = target
        elif ftype in ("Rollup", "Lookup"):
            rel_ref = str(item.get("relationField") or "").strip()
            src_field = str(item.get("sourceFieldName") or item.get("sourceField") or "").strip()
            if fname and fname in derived_by_name:
                existing = derived_by_name[fname]
                if target and not existing["targetHint"]:
                    existing["targetHint"] = target
                if src_field and not existing["sourceField"]:
                    existing["sourceField"] = src_field
                if rel_ref and not existing["relRef"]:
                    existing["relRef"] = rel_ref
            else:
                entry = {"kind": ftype, "name": fname, "relRef": rel_ref, "targetHint": target, "sourceField": src_field}
                if fname:
                    derived_by_name[fname] = entry
                else:
                    derived_extra.append(entry)

    return {
        "active_rels": active_rels,
        "active_rel_by_alias": active_rel_by_alias,
        "reverse_rels": reverse_rels,
        "subtables": subtables,
        "subtable_by_alias": subtable_by_alias,
        "step2b_field_names": step2b_field_names,
        "rel_layout_alias_by_name": rel_layout_alias_by_name,
        "derived_refs": list(derived_by_name.values()) + derived_extra,
    }


def _expr_references_field(expression: str, field_name: str, field_alias: str) -> bool:
    """判断公式/文本组合表达式是否引用了指定字段（英文别名按词边界匹配，中文名按子串匹配）。"""
    if not expression:
        return False
    if field_alias:
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(field_alias) + r"(?![A-Za-z0-9_])", expression):
            return True
    if field_name:
        if re.fullmatch(r"[A-Za-z0-9_]+", field_name):
            if re.search(r"(?<![A-Za-z0-9_])" + re.escape(field_name) + r"(?![A-Za-z0-9_])", expression):
                return True
        elif field_name in expression:
            return True
    return False


def _resolve_derived_dependency(
    dref: Dict[str, str],
    name: str,
    meta: Dict[str, Any],
    bi_sources_to: Dict[str, set],
    meta_by_ws: Dict[str, Dict[str, Any]],
) -> Tuple[List[Tuple[str, str, str]], bool, set]:
    """解析单条 Rollup/Lookup 的外部依赖列表 [(target_ws, dep_kind, detail)]、是否需写前读结构及相关表集合。"""
    active_targets = {t for t, _ in list(meta["active_rels"].values()) + list(meta["active_rel_by_alias"].values())}
    subtable_targets = set(meta["subtables"].values()) | set(meta["subtable_by_alias"].values())
    bi_srcs = bi_sources_to.get(name, set())

    rel_ref = dref.get("relRef", "")
    target_hint = dref.get("targetHint", "")
    src_field = dref.get("sourceField", "")
    resolved_target = ""
    is_reverse_dep = False
    deps: List[Tuple[str, str, str]] = []
    needs_pre_read = False
    related: set = set()

    if rel_ref in meta["active_rels"]:
        resolved_target = meta["active_rels"][rel_ref][0]
    elif rel_ref in meta["active_rel_by_alias"]:
        resolved_target = meta["active_rel_by_alias"][rel_ref][0]
    elif rel_ref in meta["subtables"]:
        resolved_target = meta["subtables"][rel_ref]
    elif rel_ref in meta["subtable_by_alias"]:
        resolved_target = meta["subtable_by_alias"][rel_ref]
    elif rel_ref in meta["reverse_rels"]:
        resolved_target = meta["reverse_rels"][rel_ref]
        is_reverse_dep = True
    elif target_hint and target_hint in bi_srcs and target_hint not in active_targets and target_hint not in subtable_targets:
        resolved_target = target_hint
        is_reverse_dep = True
    elif rel_ref and rel_ref in bi_srcs and rel_ref not in active_targets and rel_ref not in subtable_targets:
        resolved_target = rel_ref
        is_reverse_dep = True
    elif target_hint:
        resolved_target = target_hint
    elif bi_srcs and rel_ref not in active_targets and rel_ref not in subtable_targets:
        for bsrc in sorted(bi_srcs):
            if bsrc not in active_targets and bsrc not in subtable_targets:
                related.add(bsrc)
                if bsrc != name:
                    deps.append((bsrc, "reverse", ""))
                needs_pre_read = True

    if resolved_target:
        related.add(resolved_target)
        if is_reverse_dep:
            needs_pre_read = True
            if resolved_target != name:
                deps.append((resolved_target, "reverse", ""))
        if resolved_target != name and src_field:
            target_meta = meta_by_ws.get(resolved_target) or {}
            if src_field in (target_meta.get("step2b_field_names") or set()):
                deps.append((resolved_target, "field", src_field))
                if not (target_meta.get("rel_layout_alias_by_name") or {}).get(src_field):
                    needs_pre_read = True

    return deps, needs_pre_read, related


def _extract_step2b_field_records(
    name: str,
    ws: Dict[str, Any],
    rel_layout: List[Dict[str, Any]],
    meta: Dict[str, Any],
    bi_sources_to: Dict[str, set],
    meta_by_ws: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """提取单张表所有 Step 2b 字段记录，供环路破环时做确定性字段二分（无环路径不调用）。"""
    records_by_name: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    layout_names = {
        str(it.get("name") or "").strip()
        for it in (rel_layout or [])
        if isinstance(it, dict) and str(it.get("name") or "").strip()
    }

    def ensure_rec(fname: str, kind: str) -> Dict[str, Any]:
        if fname not in records_by_name:
            records_by_name[fname] = {
                "name": fname,
                "alias": "",
                "kind": kind,
                "is_bi": False,
                "target_ws": "",
                "rel_ref": "",
                "source_field": "",
                "expression": "",
                "external_deps": [],
                "needs_pre_read": False,
                "raw_fields": [],
                "layout_items": [],
            }
            order.append(fname)
        return records_by_name[fname]

    for f in (ws.get("fields") or ws.get("customFields") or []):
        if not isinstance(f, str) or "(" not in f:
            continue
        fname, spec = _split_compact_field(f)
        if not fname:
            continue
        if spec.startswith("Relation:"):
            target, direction = _parse_relation_direction(spec[len("Relation:"):])
            if not target or direction == "reverse":
                continue
            rec = ensure_rec(fname, "Relation")
            rec["target_ws"] = target
            rec["is_bi"] = (direction == "bi")
            rec["raw_fields"].append(f)
        elif spec.startswith("SubTable:"):
            target = spec[len("SubTable:"):].split(":", 1)[0].strip()
            if not target:
                continue
            rec = ensure_rec(fname, "SubTable")
            rec["target_ws"] = target
            rec["raw_fields"].append(f)
        elif spec.startswith("Rollup:"):
            segs = [s.strip() for s in spec[len("Rollup:"):].split(".") if s.strip()]
            rel_ref = segs[0] if segs else ""
            src_field = segs[1] if len(segs) >= 3 else (
                segs[1] if len(segs) == 2 and segs[1].lower() not in ("count", "sum", "avg", "max", "min") else ""
            )
            rec = ensure_rec(fname, "Rollup")
            rec["rel_ref"] = rel_ref
            rec["source_field"] = src_field
            rec["raw_fields"].append(f)
        elif spec.startswith("Lookup:"):
            segs = [s.strip() for s in spec[len("Lookup:"):].split(".") if s.strip()]
            rel_ref = segs[0] if segs else ""
            src_field = segs[1] if len(segs) >= 2 else ""
            rec = ensure_rec(fname, "Lookup")
            rec["rel_ref"] = rel_ref
            rec["source_field"] = src_field
            rec["raw_fields"].append(f)
        elif spec in STEP2B_FORMULA_KINDS or spec.startswith(STEP2B_FORMULA_PREFIXES):
            kind = spec.split(":", 1)[0].strip()
            expr = spec.split(":", 1)[1].strip() if ":" in spec else ""
            # 仅纳入在 relationLayout 中预留或依赖本表 Step 2b 字段的公式/文本组合
            if fname in layout_names or any(
                _expr_references_field(expr, s2b_n, (meta.get("rel_layout_alias_by_name") or {}).get(s2b_n, ""))
                for s2b_n in (meta.get("step2b_field_names") or set())
                if s2b_n != fname
            ):
                rec = ensure_rec(fname, kind)
                rec["expression"] = expr
                rec["raw_fields"].append(f)

    for item in (rel_layout or []):
        if not isinstance(item, dict):
            continue
        fname = str(item.get("name") or "").strip()
        if not fname:
            continue
        ftype = str(item.get("fieldType") or item.get("type") or "").strip() or "Relation"
        rec = ensure_rec(fname, ftype)
        rec["layout_items"].append(item)
        alias = str(item.get("alias") or "").strip()
        if alias and not rec["alias"]:
            rec["alias"] = alias
        target = str(item.get("targetWorksheet") or "").strip()
        if target and not rec["target_ws"]:
            rec["target_ws"] = target
        if ftype == "Relation" and item.get("bidirectional"):
            rec["is_bi"] = True
        if ftype in ("Rollup", "Lookup"):
            rel_ref = str(item.get("relationField") or "").strip()
            src_field = str(item.get("sourceFieldName") or item.get("sourceField") or "").strip()
            if rel_ref and not rec["rel_ref"]:
                rec["rel_ref"] = rel_ref
            if src_field and not rec["source_field"]:
                rec["source_field"] = src_field
        elif ftype in STEP2B_FORMULA_KINDS:
            expr = str(item.get("expression") or (item.get("config") or {}).get("expression") or "").strip()
            if expr:
                rec["expression"] = f"{rec['expression']} {expr}".strip()

    # 计算每条记录的外部依赖与写前读取标志
    for fname in order:
        rec = records_by_name[fname]
        kind = rec["kind"]
        if kind == "SubTable" and rec["target_ws"] and rec["target_ws"] != name:
            rec["external_deps"].append((rec["target_ws"], "subtable", ""))
        elif kind in ("Rollup", "Lookup"):
            dref = {
                "kind": kind,
                "name": fname,
                "relRef": rec["rel_ref"],
                "targetHint": rec["target_ws"],
                "sourceField": rec["source_field"],
            }
            deps, pre_read, _ = _resolve_derived_dependency(dref, name, meta, bi_sources_to, meta_by_ws)
            rec["external_deps"].extend(deps)
            rec["needs_pre_read"] = pre_read

    return [records_by_name[fname] for fname in order]


def _try_split_cycle_worksheet(
    node_id: str,
    table_name: str,
    records: List[Dict[str, Any]],
    remaining_ids: set,
    nodes: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """尝试把环路中的整表或尾段按字段拆分为 part1（不依赖未就绪节点）和 part2（依赖环内未就绪节点 + 本表依赖闭包）。"""
    if len(records) < 2:
        return None
    remaining_ws = {nodes[nid]["ws_name"] for nid in remaining_ids if nodes[nid]["ws_name"] != table_name}
    part2_names: set = set()

    # 1. 种子：直接依赖 remaining 中其他表的字段进入 part2
    for rec in records:
        if any(dep_ws in remaining_ws for dep_ws, _, _ in rec["external_deps"]):
            part2_names.add(rec["name"])

    if not part2_names:
        return None

    # 2. 传递闭包：本表引用了 part2 字段的 Formula/DateFormula/FunctionFormula/Concatenate 或 Lookup/Rollup 一并进 part2
    rec_by_name = {r["name"]: r for r in records}
    changed = True
    while changed:
        changed = False
        p2_refs = []
        for pname in part2_names:
            prec = rec_by_name[pname]
            p2_refs.append((prec["name"], prec["alias"]))
        p2_tokens = {tok for pair in p2_refs for tok in pair if tok}
        for rec in records:
            if rec["name"] in part2_names:
                continue
            if rec["kind"] in ("Lookup", "Rollup") and rec["rel_ref"] in p2_tokens:
                part2_names.add(rec["name"])
                changed = True
                continue
            if rec["kind"] in STEP2B_FORMULA_KINDS and rec["expression"]:
                if any(_expr_references_field(rec["expression"], pn, pa) for pn, pa in p2_refs):
                    part2_names.add(rec["name"])
                    changed = True

    part1 = [r for r in records if r["name"] not in part2_names]
    part2 = [r for r in records if r["name"] in part2_names]
    if not part1 or not part2:
        return None

    # 计算 part1 能满足的下游能力（主动 :bi 目标集合 + 已创建字段名/别名集合）
    p1_field_tokens: set = set()
    p1_bi_targets: set = set()
    for r in part1:
        p1_field_tokens.add(r["name"])
        if r["alias"]:
            p1_field_tokens.add(r["alias"])
        if r["kind"] == "Relation" and r["is_bi"] and r["target_ws"]:
            p1_bi_targets.add(r["target_ws"])

    # 评估对 remaining 中其他节点的依赖重连与解绑收益（按边粒度拆出已被 part1 满足的边）
    rewire_to_p1: List[str] = []
    rewire_to_p2: List[Tuple[str, List[Tuple[str, str]], List[Tuple[str, str]]]] = []
    for nid in remaining_ids:
        if nid == node_id:
            continue
        other = nodes[nid]
        if node_id not in other["deps_nodes"]:
            continue
        edges = other["deps_detail"].get(node_id) or []
        met_by_p1 = [
            (dk, detail) for dk, detail in edges
            if (dk == "reverse" and other["ws_name"] in p1_bi_targets)
            or (dk == "field" and detail in p1_field_tokens)
        ]
        left_for_p2 = [e for e in edges if e not in met_by_p1]
        if edges and not left_for_p2:
            rewire_to_p1.append(nid)
        else:
            rewire_to_p2.append((nid, met_by_p1, left_for_p2))

    immediate_ready_count = sum(
        1 for nid in rewire_to_p1
        if not ((nodes[nid]["deps_nodes"] - {node_id}) & remaining_ids)
    )

    return {
        "node_id": node_id,
        "table": table_name,
        "part1": part1,
        "part2": part2,
        "rewire_to_p1": rewire_to_p1,
        "rewire_to_p2": rewire_to_p2,
        "immediate_ready_count": immediate_ready_count,
        "unblocks_count": len(rewire_to_p1),
    }


def _resolve_relation_default_deps(
    rel_defaults: List[Dict[str, Any]],
    name: str,
    meta: Dict[str, Any],
    bi_sources_to: Dict[str, set],
    meta_by_ws: Dict[str, Dict[str, Any]],
) -> Tuple[List[Tuple[str, str, str]], bool, set]:
    """解析本表 relationDefaults 中 source=='relation' 项的跨表依赖、写前读需求及相关目标表集合。"""
    deps: List[Tuple[str, str, str]] = []
    needs_pre_read = False
    related: set = set()
    for entry in rel_defaults or []:
        if not isinstance(entry, dict):
            continue
        dv_list = entry.get("defaultValue")
        if not isinstance(dv_list, list):
            continue
        for dv in dv_list:
            if not isinstance(dv, dict) or dv.get("source") != "relation":
                continue
            rel_ref = str(dv.get("relationField") or "").strip()
            src_field = str(dv.get("field") or "").strip()
            fname = str(entry.get("field") or entry.get("name") or "").strip()
            dref = {"kind": "Lookup", "name": fname, "relRef": rel_ref, "targetHint": "", "sourceField": src_field}
            d_edges, d_pre_read, d_related = _resolve_derived_dependency(dref, name, meta, bi_sources_to, meta_by_ws)
            related.update(d_related)
            if d_pre_read:
                needs_pre_read = True
            for edge in d_edges:
                if edge not in deps:
                    deps.append(edge)
    return deps, needs_pre_read, related


def plan_step2b_waves(
    pending_items: List[Dict[str, Any]],
    all_ws_by_name: Dict[str, Dict[str, Any]],
    rel_layout_by_ws: Dict[str, Any],
    rel_defaults_by_ws: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    为 Step 2b 待处理工作表构建确定性有向依赖图并自动分波（Wave 1 / Wave 2 / ...）：
    1. 默认按表分波（1 表 1 批，80% 无环应用 Subagent 数量最少、Token 最省）：
       - 反向关联依赖（:bi -> 反向 Rollup/Lookup）：从表先建 :bi，主表下一波写前 1 次 get_worksheet_structure 取反向关联 ID；
       - 跨表二次衍生依赖（目标表 Step 2b 新建的 Rollup/Lookup/Formula -> 本表 Rollup/Lookup）：目标表先于引用表；
       - 主子表列依赖（子表 Step 2b 关联列 -> 父表 SubTable）：子表先于父表；
    2. 仅当检测到真实表级环路时，自动挑选最优破环表按字段确定性拆为 p1/p2 两段，并精准重连下游依赖边；
    3. 极端纯字段级闭环仍保留兜底破环保护，保证绝不死锁。
    """
    if not pending_items:
        return []

    pending_order = [item["name"] for item in pending_items]
    pending_set = set(pending_order)
    item_by_name = {item["name"]: item for item in pending_items}

    # 提取全应用所有表的结构元数据（即使某表不在 pending_set，也能识别关联目标）
    meta_by_ws: Dict[str, Dict[str, Any]] = {}
    for wname, ws in all_ws_by_name.items():
        rl = rel_layout_by_ws.get(wname)
        meta_by_ws[wname] = _extract_step2b_worksheet_meta(ws, rl if isinstance(rl, list) else [])
    for item in pending_items:
        if item["name"] not in meta_by_ws:
            meta_by_ws[item["name"]] = _extract_step2b_worksheet_meta(item["ws"], item.get("rel_layout") or [])

    # 收集每个主表 B 收到的主动 :bi 源表集合
    bi_sources_to: Dict[str, set] = {n: set() for n in all_ws_by_name}
    for src_name, meta in meta_by_ws.items():
        for target_ws, is_bi in list(meta["active_rels"].values()) + list(meta["active_rel_by_alias"].values()):
            if is_bi and target_ws and target_ws != src_name:
                bi_sources_to.setdefault(target_ws, set()).add(src_name)

    deps_on: Dict[str, set] = {n: set() for n in pending_order}
    deps_detail: Dict[str, Dict[str, List[Tuple[str, str]]]] = {n: {} for n in pending_order}
    needs_pre_read: Dict[str, bool] = {n: False for n in pending_order}
    related_ws_map: Dict[str, set] = {n: {n} for n in pending_order}

    def add_dep_edge(src: str, target: str, dep_kind: str, detail: str = "") -> None:
        if target in pending_set and target != src:
            deps_on[src].add(target)
            edge = (dep_kind, detail)
            lst = deps_detail[src].setdefault(target, [])
            if edge not in lst:
                lst.append(edge)

    for name in pending_order:
        ws = item_by_name[name]["ws"]
        meta = meta_by_ws[name]

        # 记录本表相关表（用于精准裁剪单表任务包的 worksheetFieldsByName / fieldOptionsContext）
        for target_ws, _ in list(meta["active_rels"].values()) + list(meta["active_rel_by_alias"].values()):
            if target_ws:
                related_ws_map[name].add(target_ws)
        for target_ws in meta["reverse_rels"].values():
            if target_ws:
                related_ws_map[name].add(target_ws)
        for target_ws in list(meta["subtables"].values()) + list(meta["subtable_by_alias"].values()):
            if target_ws:
                related_ws_map[name].add(target_ws)
        for src_ws in bi_sources_to.get(name, set()):
            related_ws_map[name].add(src_ws)

        # 依赖类 3：主子表列依赖（子表在 pending_set 中时，父表排在子表之后）
        if ws.get("worksheetType") == "subTable":
            parent_ws = ws.get("parentWorksheet")
            if isinstance(parent_ws, str) and parent_ws in pending_set and parent_ws != name:
                add_dep_edge(parent_ws, name, "subtable", "")
                related_ws_map[parent_ws].add(name)
        for sub_target in set(meta["subtables"].values()) | set(meta["subtable_by_alias"].values()):
            if sub_target in pending_set and sub_target != name:
                add_dep_edge(name, sub_target, "subtable", "")

        # 依赖类 1 & 2：解析每条 Rollup / Lookup 的真实前置依赖
        for dref in meta["derived_refs"]:
            d_edges, d_pre_read, d_related = _resolve_derived_dependency(dref, name, meta, bi_sources_to, meta_by_ws)
            related_ws_map[name].update(d_related)
            if d_pre_read:
                needs_pre_read[name] = True
            for tgt, dkind, detail in d_edges:
                add_dep_edge(name, tgt, dkind, detail)

        # 跨表动态默认值（relationDefaults）：引入关联目标表上下文，并在引用反向关联或目标表 Step 2b 衍生字段时加依赖边
        ws_rel_defaults = item_by_name[name].get("rel_defaults")
        if ws_rel_defaults is None and isinstance(rel_defaults_by_ws, dict):
            ws_rel_defaults = rel_defaults_by_ws.get(name) or []
        if isinstance(ws_rel_defaults, list) and ws_rel_defaults:
            rd_edges, rd_pre_read, rd_related = _resolve_relation_default_deps(
                ws_rel_defaults, name, meta, bi_sources_to, meta_by_ws
            )
            related_ws_map[name].update(rd_related)
            if rd_pre_read:
                needs_pre_read[name] = True
            for tgt, dkind, detail in rd_edges:
                add_dep_edge(name, tgt, dkind, detail)

    # 构建节点级调度图（默认每表 1 节点；仅遇环路时把破环表局部拆为 p1/p2 两节点）
    nodes: Dict[str, Dict[str, Any]] = {}
    node_order: List[str] = []
    for idx, name in enumerate(pending_order):
        nodes[name] = {
            "node_id": name,
            "ws_name": name,
            "task_id": f"step2b-rel-{normalize_name(name)}",
            "base_item": item_by_name[name],
            "deps_nodes": set(deps_on[name]),
            "deps_detail": {k: list(v) for k, v in deps_detail[name].items()},
            "needs_pre_read": bool(needs_pre_read[name]),
            "related_ws": set(related_ws_map[name]),
            "part_index": None,
            "total_parts": None,
            "is_last_part": True,
            "deferred_fields": [],
            "completed_prev_fields": [],
            "orig_order": (idx, 0),
        }
        node_order.append(name)

    assigned_wave: Dict[str, int] = {}
    effective_dep_nodes: Dict[str, List[str]] = {}
    remaining = list(node_order)
    wave_num = 1

    while remaining:
        ready = [nid for nid in remaining if nodes[nid]["deps_nodes"].issubset(assigned_wave.keys())]
        if not ready:
            # 检测到真实表级环路：尝试挑选最优节点（整表或当前尾段，单表最多拆 3 段）按字段局部二分
            remaining_set = set(remaining)
            best_split: Optional[Dict[str, Any]] = None
            best_score: Optional[Tuple[int, int, int, int]] = None
            for nid in remaining:
                nd = nodes[nid]
                if not nd["is_last_part"] or (nd["total_parts"] or 1) >= 3:
                    continue
                tname = nd["ws_name"]
                recs = _extract_step2b_field_records(
                    tname,
                    nd["base_item"]["ws"],
                    nd["base_item"].get("rel_layout") or [],
                    meta_by_ws[tname],
                    bi_sources_to,
                    meta_by_ws,
                )
                cand = _try_split_cycle_worksheet(nid, tname, recs, remaining_set, nodes)
                if cand is None:
                    continue
                score = (-cand["immediate_ready_count"], -cand["unblocks_count"], len(cand["part2"]), nd["orig_order"][0])
                if best_score is None or score < best_score:
                    best_score = score
                    best_split = cand

            if best_split is not None:
                orig_id = best_split["node_id"]
                tname = best_split["table"]
                orig = nodes[orig_id]
                part1 = best_split["part1"]
                part2 = best_split["part2"]
                p1_idx = orig["part_index"] or 1
                p2_idx = p1_idx + 1
                new_total = p2_idx
                p1_id = f"{tname}::p{p1_idx}"
                p2_id = f"{tname}::p{p2_idx}"
                p1_names = [r["name"] for r in part1]
                p2_names = [r["name"] for r in part2]
                p1_name_set = set(p1_names)
                p2_name_set = set(p2_names)
                prev_completed = list(orig["completed_prev_fields"])

                # 按就绪程度拆分 relationDefaults：关联已在本段/前段且不依赖 remaining 未就绪表的默认值直接归入 p1，其余留给尾段
                orig_rel_defaults = list(orig["base_item"].get("rel_defaults") or [])
                p1_rel_tokens = {r["name"] for r in part1} | {r["alias"] for r in part1 if r["alias"]} | set(prev_completed)
                p2_rel_tokens = {r["name"] for r in part2} | {r["alias"] for r in part2 if r["alias"]}
                other_remaining_ws = {nodes[n]["ws_name"] for n in remaining_set if nodes[n]["ws_name"] != tname}
                p1_rel_defaults: List[Dict[str, Any]] = []
                p2_rel_defaults: List[Dict[str, Any]] = []
                for rd_entry in orig_rel_defaults:
                    rd_edges, _, _ = _resolve_relation_default_deps(
                        [rd_entry], tname, meta_by_ws[tname], bi_sources_to, meta_by_ws
                    )
                    dv_rels = [
                        str(dv.get("relationField") or "").strip()
                        for dv in (rd_entry.get("defaultValue") or [])
                        if isinstance(dv, dict) and dv.get("source") == "relation"
                    ]
                    needs_p2_rel = any(rr in p2_rel_tokens for rr in dv_rels)
                    needs_remaining_ws = any(dep_ws in other_remaining_ws for dep_ws, _, _ in rd_edges)
                    if not needs_p2_rel and not needs_remaining_ws and (not dv_rels or any(rr in p1_rel_tokens for rr in dv_rels)):
                        p1_rel_defaults.append(rd_entry)
                    else:
                        p2_rel_defaults.append(rd_entry)

                def _slice_ws_and_item(
                    part_recs: List[Dict[str, Any]],
                    exclude_names: set,
                    keep_reqs: bool,
                    part_defaults: List[Dict[str, Any]],
                ) -> Dict[str, Any]:
                    base_ws = orig["base_item"]["ws"]
                    ws_copy = dict(base_ws)
                    f_key = "fields" if "fields" in base_ws else ("customFields" if "customFields" in base_ws else "fields")
                    orig_fields = list(base_ws.get(f_key) or [])
                    filtered_ws_fields = []
                    for f in orig_fields:
                        if isinstance(f, str) and "(" in f and _split_compact_field(f)[0] in exclude_names:
                            continue
                        filtered_ws_fields.append(f)
                    ws_copy[f_key] = filtered_ws_fields
                    if not keep_reqs:
                        ws_copy["requirements"] = []
                        if "uniqueIndexes" in ws_copy:
                            ws_copy["uniqueIndexes"] = []
                    part_raw_fields: List[str] = []
                    part_rel_layout: List[Dict[str, Any]] = []
                    for r in part_recs:
                        part_raw_fields.extend(r["raw_fields"])
                        part_rel_layout.extend(r["layout_items"])
                    return {
                        "name": tname,
                        "ws": ws_copy,
                        "fields": part_raw_fields,
                        "rel_layout": part_rel_layout,
                        "rel_defaults": part_defaults,
                    }

                def _resolve_target_nid(dep_ws: str) -> Optional[str]:
                    if dep_ws in nodes:
                        return dep_ws
                    for k in (3, 2, 1):
                        cand_id = f"{dep_ws}::p{k}"
                        if cand_id in nodes:
                            return cand_id
                    return None

                def _resolve_part_deps(part_recs: List[Dict[str, Any]], part_defaults: List[Dict[str, Any]]) -> Tuple[set, Dict[str, List[Tuple[str, str]]], bool]:
                    p_deps: set = set()
                    p_detail: Dict[str, List[Tuple[str, str]]] = {}
                    p_pre_read = any(r["needs_pre_read"] for r in part_recs)
                    for r in part_recs:
                        for dep_ws, dkind, detail in r["external_deps"]:
                            if dep_ws == tname:
                                continue
                            target_nid = _resolve_target_nid(dep_ws)
                            if not target_nid:
                                continue
                            p_deps.add(target_nid)
                            edge = (dkind, detail)
                            lst = p_detail.setdefault(target_nid, [])
                            if edge not in lst:
                                lst.append(edge)
                    if part_defaults:
                        rd_edges, rd_pre_read, _ = _resolve_relation_default_deps(
                            part_defaults, tname, meta_by_ws[tname], bi_sources_to, meta_by_ws
                        )
                        if rd_pre_read:
                            p_pre_read = True
                        for dep_ws, dkind, detail in rd_edges:
                            if dep_ws == tname:
                                continue
                            target_nid = _resolve_target_nid(dep_ws)
                            if target_nid:
                                p_deps.add(target_nid)
                                edge = (dkind, detail)
                                lst = p_detail.setdefault(target_nid, [])
                                if edge not in lst:
                                    lst.append(edge)
                    return p_deps, p_detail, p_pre_read

                p1_deps, p1_detail, p1_pre_read = _resolve_part_deps(part1, p1_rel_defaults)
                # 保留原节点对本表前序分段（如 p1）的已就绪依赖
                for prev_dep in orig["deps_nodes"]:
                    if prev_dep in assigned_wave and nodes.get(prev_dep, {}).get("ws_name") == tname:
                        p1_deps.add(prev_dep)
                p2_deps, p2_detail, p2_pre_read = _resolve_part_deps(part2, p2_rel_defaults)
                p2_deps.add(p1_id)
                # 若 part2 引用了 part1 中未预留明确 alias 的 Relation/SubTable，则开放写前 1 次结构读取
                p1_no_alias_names = {r["name"] for r in part1 if r["kind"] in ("Relation", "SubTable") and not r["alias"]}
                if any(r["kind"] in ("Lookup", "Rollup") and r["rel_ref"] in p1_no_alias_names for r in part2):
                    p2_pre_read = True

                # 同步更新本表已入波的前序分段 total_parts
                for exist_nd in nodes.values():
                    if exist_nd["ws_name"] == tname and exist_nd["node_id"] != orig_id and exist_nd["part_index"] is not None:
                        exist_nd["total_parts"] = new_total

                # 先移除原节点再写入新段（当 orig_id == p1_id 如拆 p2 -> p2+p3 时安全覆写）
                del nodes[orig_id]
                nodes[p1_id] = {
                    "node_id": p1_id,
                    "ws_name": tname,
                    "task_id": f"step2b-rel-{normalize_name(tname)}-p{p1_idx}",
                    "base_item": _slice_ws_and_item(part1, p2_name_set, keep_reqs=False, part_defaults=p1_rel_defaults),
                    "deps_nodes": p1_deps & set(assigned_wave.keys()),
                    "deps_detail": p1_detail,
                    "needs_pre_read": p1_pre_read,
                    "related_ws": set(orig["related_ws"]),
                    "part_index": p1_idx,
                    "total_parts": new_total,
                    "is_last_part": False,
                    "deferred_fields": p2_names,
                    "completed_prev_fields": prev_completed,
                    "orig_order": (orig["orig_order"][0], p1_idx),
                }
                nodes[p2_id] = {
                    "node_id": p2_id,
                    "ws_name": tname,
                    "task_id": f"step2b-rel-{normalize_name(tname)}-p{p2_idx}",
                    "base_item": _slice_ws_and_item(part2, p1_name_set, keep_reqs=True, part_defaults=p2_rel_defaults),
                    "deps_nodes": p2_deps,
                    "deps_detail": p2_detail,
                    "needs_pre_read": p2_pre_read,
                    "related_ws": set(orig["related_ws"]),
                    "part_index": p2_idx,
                    "total_parts": new_total,
                    "is_last_part": True,
                    "deferred_fields": [],
                    "completed_prev_fields": prev_completed + p1_names,
                    "orig_order": (orig["orig_order"][0], p2_idx),
                }

                # 重连 remaining 中其他节点对原节点 orig_id 的依赖边（已被 p1 满足的边归 p1，剩余边归 p2）
                for other_nid in best_split["rewire_to_p1"]:
                    ond = nodes[other_nid]
                    ond["deps_nodes"].discard(orig_id)
                    ond["deps_nodes"].add(p1_id)
                    if orig_id in ond["deps_detail"]:
                        ond["deps_detail"][p1_id] = ond["deps_detail"].pop(orig_id)
                for other_nid, met_by_p1, left_for_p2 in best_split["rewire_to_p2"]:
                    ond = nodes[other_nid]
                    ond["deps_nodes"].discard(orig_id)
                    ond["deps_detail"].pop(orig_id, None)
                    if met_by_p1:
                        ond["deps_nodes"].add(p1_id)
                        ond["deps_detail"][p1_id] = list(met_by_p1)
                    ond["deps_nodes"].add(p2_id)
                    ond["deps_detail"][p2_id] = list(left_for_p2)

                # 用 [p1_id, p2_id] 替换 remaining 和 node_order 中的 orig_id
                rem_idx = remaining.index(orig_id)
                remaining[rem_idx:rem_idx + 1] = [p1_id, p2_id]
                ord_idx = node_order.index(orig_id)
                node_order[ord_idx:ord_idx + 1] = [p1_id, p2_id]
                ready = [p1_id]
            else:
                # 兜底保护（极端纯字段闭环）：取当前顺序最前的一项破环，仅保留已就绪依赖
                breaker = remaining[0]
                nodes[breaker]["deps_nodes"] = nodes[breaker]["deps_nodes"] & set(assigned_wave.keys())
                ready = [breaker]

        for nid in ready:
            assigned_wave[nid] = wave_num
            ordered_deps = [d for d in node_order if d in nodes[nid]["deps_nodes"]]
            effective_dep_nodes[nid] = ordered_deps
            remaining.remove(nid)
        wave_num += 1

    # 按 (waveIndex, Plan 原始顺序, 分段序号) 输出
    planned_ids = sorted(node_order, key=lambda nid: (assigned_wave[nid], nodes[nid]["orig_order"]))
    result: List[Dict[str, Any]] = []
    for nid in planned_ids:
        nd = nodes[nid]
        item = dict(nd["base_item"])
        dep_nids = effective_dep_nodes[nid]
        dep_ws: List[str] = []
        for dn in dep_nids:
            dws = nodes[dn]["ws_name"]
            if dws not in dep_ws:
                dep_ws.append(dws)
        item["taskId"] = nd["task_id"]
        item["waveIndex"] = assigned_wave[nid]
        item["dependsOnWorksheets"] = dep_ws
        item["dependsOnTaskIds"] = [nodes[dn]["task_id"] for dn in dep_nids]
        item["needsPreReadStructure"] = bool(nd["needs_pre_read"])
        item["relatedWorksheets"] = nd["related_ws"]
        if nd["part_index"] is not None:
            item["partIndex"] = nd["part_index"]
            item["totalParts"] = nd["total_parts"]
            item["isLastPart"] = nd["is_last_part"]
            item["deferredFields"] = nd["deferred_fields"]
            item["completedInPrevPartFields"] = nd["completed_prev_fields"]
        result.append(item)
    return result


def _extract_referenced_worksheets(ws: Dict[str, Any], rel_layout: List[Dict[str, Any]], known_names: set) -> set:
    refs = set()
    parent_ws = ws.get("parentWorksheet")
    if isinstance(parent_ws, str) and parent_ws in known_names:
        refs.add(parent_ws)
    for item in rel_layout or []:
        if isinstance(item, dict):
            target_ws = item.get("targetWorksheet")
            if isinstance(target_ws, str) and target_ws in known_names:
                refs.add(target_ws)
    for f in (ws.get("fields") or ws.get("customFields") or []):
        if not isinstance(f, str) or "(" not in f:
            continue
        spec = f.split("(", 1)[1].rstrip(")")
        for prefix in ("Relation:", "SubTable:"):
            if spec.startswith(prefix):
                target_name = spec[len(prefix):].split(":", 1)[0].strip()
                if target_name in known_names:
                    refs.add(target_name)
    return refs


def _sort_relation_group_items(grp: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """组内主从拓扑排序：确保子表（subTable）、被 SubTable/Lookup/Rollup 依赖的目标表，以及向含 Lookup 表发起 :bi 的源表排在前面。"""
    if len(grp) <= 1:
        return grp
    names_in_grp = {item["name"] for item in grp}
    # 依赖关系：若 parent 依赖 child 先完成（如 child 是 subTable，或 parent 有 SubTable/Lookup/Rollup 指向 child），则 child -> parent
    deps_on: Dict[str, set] = {item["name"]: set() for item in grp}
    has_lookup: Dict[str, bool] = {}
    active_rel_targets: Dict[str, set] = {item["name"]: set() for item in grp}
    bi_targets: Dict[str, set] = {item["name"]: set() for item in grp}

    for item in grp:
        name = item["name"]
        ws = item.get("ws") or {}
        lookup_found = False
        if ws.get("worksheetType") == "subTable":
            parent_ws = ws.get("parentWorksheet")
            if isinstance(parent_ws, str) and parent_ws in names_in_grp and parent_ws != name:
                deps_on[parent_ws].add(name)
        for rel in item.get("rel_layout") or []:
            if not isinstance(rel, dict):
                continue
            ftype = str(rel.get("type") or rel.get("fieldType") or "")
            target_ws = rel.get("targetWorksheet")
            if ftype == "Lookup":
                lookup_found = True
            if ftype == "Relation" and isinstance(target_ws, str) and target_ws in names_in_grp and target_ws != name:
                active_rel_targets[name].add(target_ws)
                if rel.get("bidirectional") is True:
                    bi_targets[name].add(target_ws)
            if ftype in ("SubTable", "Lookup", "Rollup") and isinstance(target_ws, str) and target_ws in names_in_grp and target_ws != name:
                deps_on[name].add(target_ws)
        for f in (ws.get("fields") or ws.get("customFields") or []):
            if not isinstance(f, str):
                continue
            if "(Lookup:" in f:
                lookup_found = True
            if "(SubTable:" in f:
                sub_name = f.split("(SubTable:", 1)[1].rstrip(")").split(":", 1)[0].strip()
                if sub_name in names_in_grp and sub_name != name:
                    deps_on[name].add(sub_name)
            if "(Relation:" in f:
                spec = f.split("(Relation:", 1)[1].rstrip(")")
                parts = [p.strip() for p in spec.split(":")]
                target_name = parts[0] if parts else ""
                direction = parts[2].lower() if len(parts) >= 3 else ""
                if target_name in names_in_grp and target_name != name and direction != "reverse":
                    active_rel_targets[name].add(target_name)
                    if direction == "bi":
                        bi_targets[name].add(target_name)
        has_lookup[name] = lookup_found

    # 若源表 A 主动向目标表 B 发 :bi，且 B 含 Lookup 但未主动建 Relation 指向 A，则 A 需先于 B 执行以生成反向关联
    for src, targets in bi_targets.items():
        for dst in targets:
            if has_lookup.get(dst) and src not in active_rel_targets.get(dst, set()):
                deps_on[dst].add(src)

    item_by_name = {item["name"]: item for item in grp}
    orig_order = [item["name"] for item in grp]
    placed: List[str] = []
    placed_set: set = set()
    # 优先级：1. subTable 优先；2. 无未就绪依赖的表按原顺序输出
    remaining = sorted(orig_order, key=lambda n: (0 if (item_by_name[n].get("ws") or {}).get("worksheetType") == "subTable" else 1, orig_order.index(n)))
    while remaining:
        progressed = False
        for n in list(remaining):
            if deps_on[n].issubset(placed_set):
                placed.append(n)
                placed_set.add(n)
                remaining.remove(n)
                progressed = True
                break
        if not progressed:
            # 存在循环引用时按剩余顺序兜底
            n = remaining.pop(0)
            placed.append(n)
            placed_set.add(n)
    return [item_by_name[n] for n in placed]


def group_relation_worksheets(
    rel_items: List[Dict[str, Any]],
    all_ws_names: List[str],
    max_group_size: int = MAX_RELATION_GROUP_SIZE,
) -> List[List[Dict[str, Any]]]:
    """按跨表关联连通性（含共同指向同一目标主表）聚拢并按上限保序分箱，消除反向关联并发锁竞争且减少 Subagent 冷启动。"""
    if not rel_items:
        return []
    if len(rel_items) <= max_group_size:
        return [_sort_relation_group_items(rel_items)]

    known = set(all_ws_names)
    n = len(rel_items)
    idx_by_name = {item["name"]: i for i, item in enumerate(rel_items)}
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int):
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    holders_by_target: Dict[str, List[int]] = {}
    for i, item in enumerate(rel_items):
        for target_name in _extract_referenced_worksheets(item["ws"], item["rel_layout"], known):
            if target_name in idx_by_name and idx_by_name[target_name] != i:
                union(i, idx_by_name[target_name])
            holders_by_target.setdefault(target_name, []).append(i)

    for holders in holders_by_target.values():
        first = holders[0]
        for other in holders[1:]:
            union(first, other)

    comp_map: Dict[int, List[Dict[str, Any]]] = {}
    comp_order: List[int] = []
    for i, item in enumerate(rel_items):
        root = find(i)
        if root not in comp_map:
            comp_map[root] = []
            comp_order.append(root)
        comp_map[root].append(item)

    atomic_chunks: List[List[Dict[str, Any]]] = []
    for root in comp_order:
        comp = comp_map[root]
        for start in range(0, len(comp), max_group_size):
            atomic_chunks.append(comp[start : start + max_group_size])

    groups: List[List[Dict[str, Any]]] = []
    for chunk in atomic_chunks:
        placed = False
        for grp in groups:
            if len(grp) + len(chunk) <= max_group_size:
                grp.extend(chunk)
                placed = True
                break
        if not placed:
            groups.append(list(chunk))
    return [_sort_relation_group_items(g) for g in groups]


def current_rule_notes(app_dir, context, run_id):
    notes = dict(context.get("businessRulesNotesByWorksheet") or {})
    folder = os.path.join(app_dir, ".build", "receipts")
    for filename in os.listdir(folder) if os.path.isdir(folder) else []:
        if not filename.startswith("step2a-") or not filename.endswith(".json"):
            continue
        receipt = load_json(os.path.join(folder, filename)) or {}
        if (receipt.get("runId") != run_id or receipt.get("taskId") != filename[:-5]
                or receipt.get("status") != "succeeded"
                or (receipt.get("verification") or {}).get("passed") is not True):
            continue
        outputs = receipt.get("outputs") or {}
        name = outputs.get("worksheetName")
        if name and outputs.get("worksheetId") and outputs["worksheetId"] == context.get("worksheetIdByName", {}).get(name):
            notes[name] = outputs.get("businessRulesNotes") or []
    return notes


def current_role_mappings(
    app_dir: str,
    context: Dict[str, Any],
    plan_roles: List[Any],
) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """合并 hap-context.json 与当前运行已通过的 step8 角色回执，确保经 reviewLaterTasks 提前准备阶段 4 时不丢失已建角色 ID。"""
    raw_role_ctx = context.get("roleContext", [])
    role_ctx: List[Dict[str, Any]] = [
        dict(r) for r in raw_role_ctx if isinstance(r, dict)
    ] if isinstance(raw_role_ctx, list) else []
    raw_ids = context.get("roleIdByName", {})
    role_ids: Dict[str, str] = dict(raw_ids) if isinstance(raw_ids, dict) else {}

    scope_by_name: Dict[str, str] = {
        str(r.get("name")): str(r["roleScope"])
        for r in (plan_roles or [])
        if isinstance(r, dict) and r.get("name") and r.get("roleScope")
    }
    run_id = (load_json(os.path.join(app_dir, ".build", "run.json")) or {}).get("runId", "")
    folder = os.path.join(app_dir, ".build", "receipts")
    if run_id and os.path.isdir(folder):
        for filename in sorted(os.listdir(folder)):
            if not filename.startswith("step8-") or not filename.endswith(".json"):
                continue
            receipt = load_json(os.path.join(folder, filename)) or {}
            if (
                receipt.get("runId") != run_id
                or receipt.get("taskId") != filename[:-5]
                or receipt.get("status") != "succeeded"
                or (receipt.get("verification") or {}).get("passed") is not True
            ):
                continue
            outputs = receipt.get("outputs") or {}
            if isinstance(outputs.get("roleIdByName"), dict):
                for rn, rid in outputs["roleIdByName"].items():
                    if rn and rid:
                        role_ids[str(rn)] = str(rid)
            r_name = outputs.get("roleName") or (receipt.get("target") or {}).get("name")
            r_id = outputs.get("roleId") or (role_ids.get(str(r_name)) if r_name else None)
            if r_name and r_id:
                role_ids[str(r_name)] = str(r_id)
                if outputs.get("roleScope"):
                    scope_by_name[str(r_name)] = str(outputs["roleScope"])

    for entry in role_ctx:
        r_name = entry.get("name")
        if r_name in role_ids and not entry.get("id"):
            entry["id"] = role_ids[r_name]
    names_with_id = {r.get("name") for r in role_ctx if r.get("name") and r.get("id")}
    for role_name, role_id in role_ids.items():
        if role_name and role_id and role_name not in names_with_id:
            item: Dict[str, Any] = {"name": role_name, "id": role_id}
            if role_name in scope_by_name:
                item["roleScope"] = scope_by_name[role_name]
            role_ctx.append(item)
            names_with_id.add(role_name)
    return role_ctx, role_ids


def get_stage_tasks_definitions(app_dir: str, stage: str) -> List[Dict[str, Any]]:
    plan = load_json(os.path.join(app_dir, "hap-plan.json")) or {}
    context = load_json(os.path.join(app_dir, "hap-context.json")) or {}
    ws_context = load_json(os.path.join(app_dir, "worksheetContext.json")) or {}
    overview_md = load_text(os.path.join(app_dir, "overview.md"))

    app_name = plan.get("appName") or plan.get("name") or context.get("appName") or os.path.basename(app_dir)
    app_id = context.get("appId", "")
    org_id = plan.get("orgId") or plan.get("org_id") or context.get("orgId") or context.get("org_id", "")
    app_lang = plan.get("language") or context.get("language") or "zh-CN"
    app_color = plan.get("appColor", "")
    app_reqs = plan.get("requirements", [])
    nav_groups = plan.get("navGroups") or plan.get("sections") or []
    def _strip_entity_color(items: List[Any]) -> List[Any]:
        return [
            {k: v for k, v in item.items() if k != "color"} if isinstance(item, dict) else item
            for item in items
        ]

    worksheets = _strip_entity_color(plan.get("worksheets", []))
    custom_pages = _strip_entity_color(plan.get("customPages", []))
    roles = plan.get("roles", [])
    ai_assistants = _strip_entity_color(plan.get("aiAssistants") or plan.get("chatbots") or [])
    workflows = plan.get("workflows", [])
    action_workflows = extract_action_workflows(plan, context)

    ws_id_by_name = context.get("worksheetIdByName", {})
    sec_id_by_name = context.get("sectionIdByName", {})
    rel_layout_by_ws = context.get("relationLayoutByWorksheet", {})
    rel_defaults_by_ws = context.get("relationDefaultsByWorksheet", {})
    ws_fields_preview = context.get("worksheetFieldsPreview", {})
    field_options_ctx = context.get("fieldOptionsContext", [])
    chatbot_id_by_name = context.get("chatbotIdByName", {})

    tasks: List[Dict[str, Any]] = []

    # 阶段 1: 应用外壳、分组与页面空壳
    if stage in ("step1", "initial"):
        tasks.append({
            "taskId": "step1-app-init",
            "taskName": f"[Step 1] 创建应用外壳 - {app_name}",
            "step": "1",
            "target": {"type": "app", "name": app_name},
            "stepFile": "build/steps/1_create_app.md",
            "references": ["references/hap-domain-app-spec.md", "references/hap-icon-palette.md"],
            "allowedTools": ["create_app", "create_app_sections", "create_app_items"],
            "receiptPath": ".build/receipts/step1-app-init.json",
            "taskContextPath": ".build/task-context/step1-app-init.json",
            "planSlice": {
                "appName": app_name,
                "appIcon": plan.get("appIcon"),
                "appColor": app_color,
                "navLayout": plan.get("navLayout"),
                "navColor": plan.get("navColor"),
                "enableExternalPortal": bool(plan.get("enableExternalPortal", False)),
                "requirements": app_reqs,
                "appLanguage": app_lang,
                "orgId": org_id,
                "navGroups": nav_groups,
                "customPages": custom_pages,
            },
            "contextSlice": {"orgId": org_id},
            "worksheetContextSlice": {},
            "desc": f"创建应用 [{app_name}]、导航分组与自定义页面空壳",
        })

    # 阶段 1.5 Pass 1: Step 2a 并发建表（Step 1b 应用说明已收归主调度器在阶段 1 内联完成）
    elif stage in ("app_created", "step2a"):
        for ws in worksheets:
            if not isinstance(ws, dict):
                continue
            name = ws.get("name", "")
            sec_name = ws.get("groupName") or ws.get("section") or ws.get("navGroup") or ""
            related_roles = [{"name": role.get("name"), "description": role.get("description")}
                             for role in roles if isinstance(role, dict)
                             and f"{name}(worksheet)" in (role.get("permissions") or [])]
            related_flows = [flow for flow in workflows if isinstance(flow, dict)
                             and isinstance(flow.get("trigger"), dict)
                             and flow["trigger"].get("source") == name]
            action_groups = plan.get("customActions") or plan.get("worksheetCustomActions") or []
            related_actions = [action for group in action_groups if isinstance(group, dict)
                               and group.get("worksheet") == name for action in group.get("actions") or []]
            ws_dump = json.dumps(ws, ensure_ascii=False).lower()
            s2a_refs = ["references/hap-domain-worksheet-spec.md"]
            if any(k in ws_dump for k in ("customfield", "customwidget", "自由字段", "自定义字段", "(48)", "(54)", ":48", ":54")):
                s2a_refs.append("references/hap-domain-custom-field-spec.md")
            if _has_formula_function_signal(ws):
                s2a_refs.append(FORMULA_FUNCTION_REF)
            tasks.append({
                "taskId": f"step2a-ws-{normalize_name(name)}",
                "taskName": f"[Step 2a] 创表 - {name}",
                "step": "2a",
                "target": {"type": "worksheet", "name": name},
                "stepFile": "build/steps/2a_create_worksheets.md",
                "references": s2a_refs,
                "allowedTools": ["create_worksheet", "update_worksheet", "update_worksheet_settings"],
                "receiptPath": f".build/receipts/step2a-ws-{normalize_name(name)}.json",
                "taskContextPath": f".build/task-context/step2a-ws-{normalize_name(name)}.json",
                "planSlice": {
                    "worksheet": ws,
                    "worksheetUsage": {"roles": related_roles, "actions": related_actions, "workflows": related_flows},
                    "fields": ws.get("fields") or ws.get("customFields") or [],
                    "appLanguage": app_lang,
                },
                "contextSlice": {
                    "appId": app_id,
                    "appSectionId": sec_id_by_name.get(sec_name, ""),
                    "sectionIdByName": sec_id_by_name,
                },
                "worksheetContextSlice": {},
                "desc": f"创建工作表与基础字段排版: {name}",
            })

    # 阶段 1.5 Pass 2: Step 2b 关联与衍生字段回填（默认单表并发 + 依赖图自动分波；若历史工程已有分组回执则保持兼容）
    elif stage in ("step2a_done", "step2b"):
        all_ws_order = [ws.get("name", "") for ws in worksheets if isinstance(ws, dict) and ws.get("name")]
        all_ws_by_name = {ws.get("name", ""): ws for ws in worksheets if isinstance(ws, dict) and ws.get("name")}
        receipts_dir = os.path.join(app_dir, ".build", "receipts")
        dispatch_reg = load_json(os.path.join(app_dir, ".build", "dispatch-registry.json")) or {}
        has_legacy_group_state = (
            (os.path.isdir(receipts_dir) and any(
                fn.startswith("step2b-rel-group-") and fn.endswith(".json")
                for fn in os.listdir(receipts_dir)
            ))
            or any(isinstance(k, str) and k.startswith("step2b-rel-group-") for k in dispatch_reg)
        )

        pending_rel_items: List[Dict[str, Any]] = []
        for ws in worksheets:
            if not isinstance(ws, dict):
                continue
            name = ws.get("name", "")
            rel_layout = rel_layout_by_ws.get(name)
            ctx_rel_defaults = rel_defaults_by_ws.get(name) if isinstance(rel_defaults_by_ws, dict) else None
            rel_defaults = _merge_relation_defaults(ws.get("relationDefaults"), ctx_rel_defaults)
            fields = ws.get("fields") or ws.get("customFields") or []
            if not _worksheet_needs_step2b(
                ws,
                rel_layout if isinstance(rel_layout, list) else None,
                rel_defaults,
            ):
                continue
            pending_rel_items.append({
                "name": name,
                "ws": ws,
                "fields": fields,
                "rel_layout": rel_layout or [],
                "rel_defaults": rel_defaults,
            })

        if has_legacy_group_state:
            rel_groups = group_relation_worksheets(pending_rel_items, all_ws_order)
            for idx, grp in enumerate(rel_groups, start=1):
                group_names = [item["name"] for item in grp]
                joined_names = "、".join(group_names)
                plan_slice: Dict[str, Any] = {
                    "groupIndex": idx,
                    "items": [
                        {
                            "worksheetName": item["name"],
                            "worksheetId": ws_id_by_name.get(item["name"], ""),
                            "worksheet": item["ws"],
                            "fields": item["fields"],
                            "relationLayout": item["rel_layout"],
                            "requirements": item["ws"].get("requirements", []),
                        }
                        for item in grp
                    ],
                    "allWorksheetOrder": all_ws_order,
                    "allRelationLayouts": rel_layout_by_ws,
                    "appLanguage": app_lang,
                }
                ctx_slice: Dict[str, Any] = {
                    "appId": app_id,
                    "worksheetIds": {item["name"]: ws_id_by_name.get(item["name"], "") for item in grp},
                    "worksheetIdByName": ws_id_by_name,
                    "worksheetFieldsByName": ws_fields_preview,
                    "fieldOptionsContext": field_options_ctx,
                }
                if len(grp) == 1:
                    only = grp[0]
                    plan_slice.update({
                        "worksheet": only["ws"],
                        "worksheetName": only["name"],
                        "fields": only["fields"],
                        "relationLayout": only["rel_layout"],
                        "uniqueIndexes": only["ws"].get("uniqueIndexes", []),
                        "requirements": only["ws"].get("requirements", []),
                    })
                    if only.get("rel_defaults"):
                        plan_slice["relationDefaults"] = only["rel_defaults"]
                    ctx_slice["worksheetId"] = ws_id_by_name.get(only["name"], "")

                has_group_reqs = any(
                    bool((item["ws"] or {}).get("requirements") or (item["ws"] or {}).get("uniqueIndexes"))
                    for item in grp
                )
                grp_refs = ["references/hap-domain-worksheet-spec.md"]
                grp_tools = ["update_worksheet"]
                if has_group_reqs:
                    grp_refs.append("references/hap-domain-worksheet-index-spec.md")
                    grp_tools.extend(["get_worksheet_index_list", "create_worksheet_index"])
                if any(_has_formula_function_signal(item["ws"], item["fields"], item["rel_layout"]) for item in grp):
                    grp_refs.append(FORMULA_FUNCTION_REF)

                tasks.append({
                    "taskId": f"step2b-rel-group-{idx}",
                    "taskName": f"[Step 2b] 关联回填第 {idx} 组 ({joined_names})",
                    "step": "2b",
                    "target": {
                        "type": "worksheet_group",
                        "name": f"group-{idx}",
                        "worksheets": group_names,
                        "worksheetIds": {n: ws_id_by_name.get(n, "") for n in group_names},
                    },
                    "stepFile": "build/steps/2b_create_relations.md",
                    "references": grp_refs,
                    "allowedTools": grp_tools,
                    "receiptPath": f".build/receipts/step2b-rel-group-{idx}.json",
                    "taskContextPath": f".build/task-context/step2b-rel-group-{idx}.json",
                    "planSlice": plan_slice,
                    "contextSlice": ctx_slice,
                    "worksheetContextSlice": {},
                    "desc": f"按预留行号逐表顺序补充跨表关联与衍生字段（第 {idx} 组：{joined_names}）",
                })
        else:
            planned_waves = plan_step2b_waves(pending_rel_items, all_ws_by_name, rel_layout_by_ws, rel_defaults_by_ws)
            total_waves = max((it["waveIndex"] for it in planned_waves), default=0)
            for item in planned_waves:
                name = item["name"]
                task_id = item.get("taskId") or f"step2b-rel-{normalize_name(name)}"
                ws = item["ws"]
                fields = item["fields"]
                rel_layout = item["rel_layout"]
                rel_defaults = item.get("rel_defaults") or []
                ws_reqs = ws.get("requirements") or []
                ws_unique_indexes = ws.get("uniqueIndexes") or []
                wave_idx = item["waveIndex"]
                dep_ws = item["dependsOnWorksheets"]
                dep_task_ids = item["dependsOnTaskIds"]
                needs_pre_read = item["needsPreReadStructure"]
                rel_ws_set = item["relatedWorksheets"]
                part_idx = item.get("partIndex")
                total_parts = item.get("totalParts")

                s2b_refs = ["references/hap-domain-worksheet-spec.md"]
                s2b_tools = ["update_worksheet"]
                if needs_pre_read:
                    s2b_tools.append("get_worksheet_structure")
                if ws_reqs or ws_unique_indexes:
                    s2b_refs.append("references/hap-domain-worksheet-index-spec.md")
                    s2b_tools.extend(["get_worksheet_index_list", "create_worksheet_index"])
                if _has_formula_function_signal(ws, fields, rel_layout):
                    s2b_refs.append(FORMULA_FUNCTION_REF)

                sliced_fields_preview = (
                    {k: v for k, v in ws_fields_preview.items() if k in rel_ws_set}
                    if isinstance(ws_fields_preview, dict) else {}
                )
                if not sliced_fields_preview and isinstance(ws_fields_preview, dict):
                    sliced_fields_preview = ws_fields_preview
                sliced_options_ctx = (
                    [entry for entry in field_options_ctx if isinstance(entry, dict) and entry.get("name") in rel_ws_set]
                    if isinstance(field_options_ctx, list) else field_options_ctx
                )
                sliced_rel_layouts = (
                    {k: v for k, v in rel_layout_by_ws.items() if k in rel_ws_set}
                    if isinstance(rel_layout_by_ws, dict) else {}
                )

                wave_label = f"第{wave_idx}波/" if total_waves > 1 else ""
                part_label = f"({part_idx}/{total_parts})" if part_idx and total_parts else ""
                plan_slice: Dict[str, Any] = {
                    "worksheetName": name,
                    "worksheet": ws,
                    "fields": fields,
                    "relationLayout": rel_layout,
                    "waveIndex": wave_idx,
                    "totalWaves": total_waves,
                    "dependsOnWorksheets": dep_ws,
                    "needsPreReadStructure": needs_pre_read,
                    "allWorksheetOrder": all_ws_order,
                    "allRelationLayouts": sliced_rel_layouts,
                    "uniqueIndexes": ws_unique_indexes,
                    "requirements": ws_reqs,
                    "appLanguage": app_lang,
                }
                if rel_defaults:
                    plan_slice["relationDefaults"] = rel_defaults
                if part_idx and total_parts:
                    plan_slice["partIndex"] = part_idx
                    plan_slice["totalParts"] = total_parts
                    plan_slice["isLastPart"] = bool(item.get("isLastPart", part_idx == total_parts))
                    if item.get("deferredFields"):
                        plan_slice["deferredFields"] = item["deferredFields"]
                    if item.get("completedInPrevPartFields"):
                        plan_slice["completedInPrevPartFields"] = item["completedInPrevPartFields"]

                tasks.append({
                    "taskId": task_id,
                    "taskName": f"[Step 2b] {wave_label}关联回填{part_label} - {name}",
                    "step": "2b",
                    "waveIndex": wave_idx,
                    "dependsOnTaskIds": dep_task_ids,
                    "target": {"type": "worksheet", "id": ws_id_by_name.get(name, ""), "name": name},
                    "stepFile": "build/steps/2b_create_relations.md",
                    "references": s2b_refs,
                    "allowedTools": s2b_tools,
                    "receiptPath": f".build/receipts/{task_id}.json",
                    "taskContextPath": f".build/task-context/{task_id}.json",
                    "planSlice": plan_slice,
                    "contextSlice": {
                        "appId": app_id,
                        "worksheetId": ws_id_by_name.get(name, ""),
                        "worksheetIdByName": ws_id_by_name,
                        "worksheetFieldsByName": sliced_fields_preview,
                        "fieldOptionsContext": sliced_options_ctx,
                    },
                    "worksheetContextSlice": {},
                    "desc": f"按预留行号补充跨表关联与衍生字段{part_label}: {name}",
                })

    # 阶段 2: Step 3 单表全要素 + Step 4a AI 助手实体创建
    elif stage in ("worksheets_created", "phase2_single_table"):
        run = load_json(os.path.join(app_dir, ".build", "run.json")) or {}
        rule_notes = current_rule_notes(app_dir, context, run.get("runId"))
        top_ca = plan.get("customActions") or plan.get("worksheetCustomActions") or []
        ca_by_ws: Dict[str, List[Dict[str, Any]]] = {}
        if isinstance(top_ca, list):
            for item in top_ca:
                if isinstance(item, dict) and "worksheet" in item:
                    ca_by_ws[item["worksheet"]] = item.get("actions", [])

        for ws in worksheets:
            if not isinstance(ws, dict):
                continue
            name = ws.get("name", "")
            ws_id = ws_id_by_name.get(name, "")
            rules = ws.get("businessRules") or ws.get("businessRulesNotes") or []
            views = ws.get("views", [])
            custom_actions = ws.get("customActions") or ws.get("worksheetCustomActions") or ca_by_ws.get(name, [])
            # 子表字段可能在父表挂载之后才由另一关联组回填；交给父表任务在阶段门禁后核对。
            # 只提供定位线索，实际列必须来自在线结构，不能把尚未创建的 alias 当作事实。
            subtable_checks = []
            for item in rel_layout_by_ws.get(name, []) or []:
                if isinstance(item, dict) and item.get("fieldType") == "SubTable" and item.get("targetWorksheet"):
                    child = item["targetWorksheet"]
                    subtable_checks.append({"name": item.get("name", ""), "alias": item.get("alias", ""),
                                            "worksheetName": child, "worksheetId": ws_id_by_name.get(child, "")})
            # 旧工程没有 relationLayout 时从原计划补充定位信息，不改变原任务归属。
            if not subtable_checks:
                for field in ws.get("fields") or ws.get("customFields") or []:
                    if isinstance(field, str) and "(SubTable:" in field:
                        label, spec = field.split("(SubTable:", 1)
                        child = spec.rstrip(")").strip()
                        if child:
                            subtable_checks.append({"name": label.strip(), "alias": "", "worksheetName": child,
                                                    "worksheetId": ws_id_by_name.get(child, "")})
            tasks.append({
                "taskId": f"step3-view-act-{normalize_name(name)}",
                "taskName": f"[Step 3] 单表全要素配置 - {name}",
                "step": "3",
                "target": {"type": "worksheet", "id": ws_id, "name": name},
                "stepFile": "build/steps/3_create_actions_views_rules.md",
                "references": [
                    "references/hap-domain-view-spec.md",
                    "references/hap-domain-custom-action-spec.md",
                    "references/hap-domain-business-rule-spec.md",
                ],
                "allowedTools": [
                    "get_worksheet_structure",
                    *(["update_worksheet"] if subtable_checks else []),
                    "get_custom_action_list",
                    "create_custom_actions",
                    "create_view",
                    "get_view_structure",
                    "update_view",
                    "get_business_rule_list",
                    "create_business_rule",
                ],
                "receiptPath": f".build/receipts/step3-view-act-{normalize_name(name)}.json",
                "taskContextPath": f".build/task-context/step3-view-act-{normalize_name(name)}.json",
                "planSlice": {
                    "worksheetName": name,
                    "businessRules": rules,
                    "views": views,
                    "customActions": custom_actions,
                    "requirements": ws.get("requirements", []),
                    "appLanguage": app_lang,
                },
                "contextSlice": {
                    "appId": app_id,
                    "worksheetId": ws_id,
                    "worksheetIdByName": ws_id_by_name,
                    "artifactPath": os.path.join(app_dir, ".build", "artifacts", f"worksheet-{ws_id}.json"),
                    "subtableDisplayChecks": subtable_checks,
                    "businessRulesNotes": rule_notes.get(name, []),
                },
                "worksheetContextSlice": {},
                "desc": f"拉取完整结构并配置自定义动作、视图与业务规则: {name}",
            })

        if ai_assistants:
            tasks.append({
                "taskId": "step4-chatbot",
                "taskName": "[Step 4a] 创建 AI 智能助手实体",
                "step": "4a",
                "target": {"type": "chatbot", "name": "AI智能助手"},
                "stepFile": "build/steps/4_create_chatbots.md",
                "references": ["references/hap-domain-chatbot-spec.md"],
                "allowedTools": ["create_chatbot"],
                "receiptPath": ".build/receipts/step4-chatbot.json",
                "taskContextPath": ".build/task-context/step4-chatbot.json",
                "planSlice": {
                    "aiAssistants": ai_assistants,
                    "worksheetsSummary": [{"name": w.get("name"), "description": w.get("description", "")} for w in worksheets if isinstance(w, dict)],
                    "appLanguage": app_lang,
                },
                "contextSlice": {
                    "appId": app_id,
                    "sectionIdByName": sec_id_by_name,
                    "worksheetIdByName": ws_id_by_name,
                },
                "worksheetContextSlice": {},
                "desc": "创建应用专属 AI 智能助手实体并获取 chatbotId",
            })

    # 阶段 3: Step 4b + Step 5 + Step 6 + Step 7 + Step 8 + Step 9a/9b
    elif stage in ("fields_refreshed", "phase3_configs", "page_shells_created", "phase3"):
        page_id_by_name = context.get("customPageIdByName", {})
        view_id_by_name = context.get("viewIdByName", {})
        views_by_ws = context.get("viewsByWorksheet", {})

        # Step 4b: 为每个已建 AI 助手配置关联工作流 ai_agent 节点
        for bot in ai_assistants:
            if not isinstance(bot, dict):
                continue
            b_name = bot.get("name", "")
            b_id = chatbot_id_by_name.get(b_name, "")
            if b_name and b_id:
                tasks.append({
                    "taskId": f"step4b-chatbot-config-{normalize_name(b_name)}",
                    "taskName": f"[Step 4b] 配置 AI 助手节点 - {b_name}",
                    "step": "4b",
                    "target": {"type": "chatbot", "id": b_id, "name": b_name},
                    "stepFile": "build/steps/4_create_chatbots.md",
                    "references": ["references/hap-domain-chatbot-spec.md"],
                    "allowedTools": [
                        "get_workflow_structure",
                        "get_workflow_node",
                        "update_workflow_node",
                        "publish_process",
                        "get_app_ai_models",
                        "get_app_knowledge_list",
                        "get_worksheet_structure",
                        "get_view_structure",
                    ],
                    "receiptPath": f".build/receipts/step4b-chatbot-config-{normalize_name(b_name)}.json",
                    "taskContextPath": f".build/task-context/step4b-chatbot-config-{normalize_name(b_name)}.json",
                    "planSlice": {"assistant": bot, "appLanguage": app_lang},
                    "contextSlice": {
                        "appId": app_id,
                        "chatbotId": b_id,
                        "worksheetIdByName": ws_id_by_name,
                        "viewIdByName": view_id_by_name,
                    },
                    "worksheetContextSlice": ws_context,
                    "desc": f"为 AI 助手 [{b_name}] 配置关联工作流节点并发布",
                })

        # Step 5: 示例数据（后台任务，裁剪只读/分段字段与冗余选项元数据，同时保留关联目标表 dataSource 供外键/主从映射）
        readonly_types = {
            "Divider",
            "Section",
            "AutoNumber",
            "Concatenate",
            "Formula",
            "DateFormula",
            "FormulaFunc",
            "FunctionFormula",
            "Rollup",
            "Lookup",
            "SubTable",
            "Barcode",
        }
        slim_ws_ctx = []
        ws_list_raw = ws_context.get("worksheets", []) if isinstance(ws_context, dict) else (ws_context if isinstance(ws_context, list) else [])
        for w_item in ws_list_raw:
            if not isinstance(w_item, dict):
                continue
            slim_fields = []
            for fld in w_item.get("fields", []) or []:
                if not isinstance(fld, dict) or fld.get("type") in readonly_types:
                    continue
                sf: Dict[str, Any] = {"id": fld.get("id"), "name": fld.get("name"), "type": fld.get("type")}
                if fld.get("alias"):
                    sf["alias"] = fld["alias"]
                if fld.get("dataSource"):
                    sf["dataSource"] = fld["dataSource"]
                if fld.get("options") and isinstance(fld["options"], list):
                    sf["options"] = [o.get("value") for o in fld["options"] if isinstance(o, dict) and o.get("value") and not o.get("isDelete")]
                slim_fields.append(sf)
            slim_ws_ctx.append({
                "worksheetId": w_item.get("worksheetId"),
                "worksheetName": w_item.get("worksheetName"),
                "fields": slim_fields,
            })

        step5_task_def = {
            "taskId": "step5-sample-data",
            "taskName": "[Step 5] 填充示例数据",
            "step": "5",
            "target": {"type": "sample_data", "name": "全局示例数据"},
            "stepFile": "build/steps/5_create_sample_data.md",
            "references": ["references/hap-sample-data-spec.md"],
            "allowedTools": ["batch_create_records", "get_worksheet_structure", "get_record_details", "update_record"],
            "receiptPath": ".build/receipts/step5-sample-data.json",
            "taskContextPath": ".build/task-context/step5-sample-data.json",
            "isBackground": True,
            "planSlice": {
                "worksheets": [
                    {
                        "name": w.get("name"),
                        "worksheetType": w.get("worksheetType", "normal"),
                        "parentWorksheet": w.get("parentWorksheet", ""),
                        "requirements": w.get("requirements", []),
                    }
                    for w in worksheets
                    if isinstance(w, dict)
                ],
                "appLanguage": app_lang,
            },
            "contextSlice": {
                "appId": app_id,
                "worksheetIdByName": ws_id_by_name,
            },
            "worksheetContextSlice": {"worksheets": slim_ws_ctx},
            "desc": "按示例规范填报业务记录，匹配并回读适用的示例成员与附件",
        }
        tasks.append(step5_task_def)

        # Step 6: 自定义页面组装与 summary 布局校正
        for page in custom_pages:
            if not isinstance(page, dict):
                continue
            name = page.get("name", "")
            tasks.append({
                "taskId": f"step6-page-{normalize_name(name)}",
                "taskName": f"[Step 6] 页面组件组装 - {name}",
                "step": "6",
                "target": {"type": "page", "id": page_id_by_name.get(name, ""), "name": name},
                "stepFile": "build/steps/6_create_pages.md",
                "references": [
                    "references/hap-domain-custom-page-spec.md",
                    "references/hap-chart-design-guide.md",
                    "references/hap-icon-palette.md",
                ],
                "allowedTools": ["update_custom_page", "get_custom_page_structure", "patch_custom_page_components"],
                "receiptPath": f".build/receipts/step6-page-{normalize_name(name)}.json",
                "taskContextPath": f".build/task-context/step6-page-{normalize_name(name)}.json",
                "planSlice": {"page": page, "appColor": app_color, "appLanguage": app_lang},
                "contextSlice": {
                    "appId": app_id,
                    "pageId": page_id_by_name.get(name, ""),
                    "worksheetIdByName": ws_id_by_name,
                    "viewIdByName": view_id_by_name,
                    "viewsByWorksheet": views_by_ws,
                },
                "worksheetContextSlice": ws_context,
                "desc": f"配置自定义页面组件并通过 summary 校验布局: {name}",
            })

        # Step 8: 角色精细权限并发构建（注：Step 7 应用项排序收归主调度器内联执行；工作流设计与创建在阶段 4 一体化执行）
        for role in roles:
            if not isinstance(role, dict):
                continue
            name = role.get("name", "")
            authorized_names = {
                permission[:-len("(worksheet)")]
                for permission in (role.get("permissions") or [])
                if isinstance(permission, str) and permission.endswith("(worksheet)")
            }
            raw_worksheets = ws_context.get("worksheets", []) if isinstance(ws_context, dict) else (ws_context if isinstance(ws_context, list) else [])
            role_worksheets = [w for w in raw_worksheets if isinstance(w, dict) and w.get("worksheetName") in authorized_names]
            # 阶段 2 的真实动作映射以“表名/动作名”为键。按最长真实表名前缀匹配，避免表名包含斜杠时误归属。
            raw_actions = context.get("actionIdByName", {})
            raw_actions = raw_actions if isinstance(raw_actions, dict) else {}
            known_names = sorted((n for n in ws_id_by_name if isinstance(n, str) and n), key=len, reverse=True)
            role_actions = {}
            for key, action_id in raw_actions.items():
                if not isinstance(key, str) or not isinstance(action_id, str) or not action_id:
                    continue
                owner = next((n for n in known_names if key.startswith(n + "/") and key[len(n) + 1:]), None)
                if owner in authorized_names:
                    role_actions[key] = action_id
            tasks.append({
                "taskId": f"step8-role-{normalize_name(name)}",
                "taskName": f"[Step 8] 角色权限 - {name}",
                "step": "8",
                "target": {"type": "role", "name": name},
                "stepFile": "build/steps/8_create_roles.md",
                "references": ["references/hap-domain-role-spec.md", "references/hap-app-design-guide.md"],
                "allowedTools": ["create_role", "get_role_list", "get_role_summary", "get_role_worksheet_permission", "update_role"],
                "receiptPath": f".build/receipts/step8-role-{normalize_name(name)}.json",
                "taskContextPath": f".build/task-context/step8-role-{normalize_name(name)}.json",
                "planSlice": {"role": role, "appLanguage": app_lang},
                "contextSlice": {
                    "appId": app_id,
                    "worksheetIdByName": ws_id_by_name,
                    "viewIdByName": view_id_by_name,
                    "viewsByWorksheet": views_by_ws,
                    "actionIdByName": role_actions,
                    "customPageIdByName": page_id_by_name,
                    "chatbotIdByName": chatbot_id_by_name,
                },
                "worksheetContextSlice": {"worksheets": role_worksheets},
                "desc": f"创建角色并推演精细权限矩阵: {name}",
            })

    # 阶段 4: Step 10 系统流与 Step 11 动作流「设计+创建+校验发布」一体化并发执行
    elif stage in ("config_completed", "phase4_deploy"):
        # 合并 hap-context.json 与当前运行已通过的 step8 角色回执，确保常规推进与 reviewLaterTasks 提前准备均持有完整真实角色 ID。
        role_ctx, role_ids = current_role_mappings(app_dir, context, roles)
        view_id_by_name = context.get("viewIdByName", {})
        proc_id_by_key = context.get("actionProcessIdByKey", {})
        wf_index = [{"name": w.get("name"), "description": w.get("description", ""), "trigger": w.get("trigger", {})} for w in workflows if isinstance(w, dict)]
        act_index = [{"worksheet": a.get("worksheet"), "name": a.get("name"), "description": a.get("description", "")} for a in action_workflows]

        for wf in workflows:
            if not isinstance(wf, dict):
                continue
            name = wf.get("name", "")
            tasks.append({
                "taskId": f"step10-sys-wf-{normalize_name(name)}",
                "taskName": f"[Step 10] 设计并部署系统流 - {name}",
                "step": "10",
                "target": {"type": "workflow", "name": name},
                "stepFile": "build/steps/10_create_workflows.md",
                "references": ["references/hap-workflow-design-guide.md", "references/hap-domain-workflow-spec.md"],
                "allowedTools": SYSTEM_WORKFLOW_TOOLS,
                "receiptPath": f".build/receipts/step10-sys-wf-{normalize_name(name)}.json",
                "taskContextPath": f".build/task-context/step10-sys-wf-{normalize_name(name)}.json",
                "planSlice": {
                    "workflow": wf,
                    "workflowIndex": wf_index,
                    "customActionIndex": act_index,
                    "appLanguage": app_lang,
                },
                "contextSlice": {
                    "appId": app_id,
                    "orgId": org_id,
                    "worksheetIdByName": ws_id_by_name,
                    "roleContext": role_ctx,
                    "roleIdByName": role_ids,
                    "viewIdByName": view_id_by_name,
                },
                "worksheetContextSlice": ws_context,
                "desc": f"一体化设计、创建、校验并发布系统工作流: {name}",
            })

        for act in action_workflows:
            ws_n = act.get("worksheet", "")
            act_n = act.get("name", "未命名动作流")
            comp_key = f"{ws_n}::{act_n}"
            safe_key = f"{normalize_name(ws_n)}_{normalize_name(act_n)}"
            proc_id = act.get("processId") or proc_id_by_key.get(comp_key, "")
            tasks.append({
                "taskId": f"step11-act-wf-{safe_key}",
                "taskName": f"[Step 11] 设计并部署动作流 - {ws_n}/{act_n}",
                "step": "11",
                "target": {"type": "workflow", "id": proc_id, "name": f"{ws_n}/{act_n}"},
                "stepFile": "build/steps/11_create_action_workflows.md",
                "references": ["references/hap-workflow-design-guide.md", "references/hap-domain-workflow-spec.md"],
                "allowedTools": ACTION_WORKFLOW_TOOLS,
                "receiptPath": f".build/receipts/step11-act-wf-{safe_key}.json",
                "taskContextPath": f".build/task-context/step11-act-wf-{safe_key}.json",
                "planSlice": {
                    "actionWorkflow": act,
                    "workflowIndex": wf_index,
                    "customActionIndex": act_index,
                    "appLanguage": app_lang,
                },
                "contextSlice": {
                    "appId": app_id,
                    "orgId": org_id,
                    "processId": proc_id,
                    "actionId": context.get("actionIdByName", {}).get(f"{ws_n}/{act_n}", ""),
                    "actionProvenance": context.get("actionProvenanceByKey", {}).get(comp_key, {}),
                    "worksheetIdByName": ws_id_by_name,
                    "roleContext": role_ctx,
                    "roleIdByName": role_ids,
                    "viewIdByName": view_id_by_name,
                },
                "worksheetContextSlice": ws_context,
                "desc": f"一体化设计节点、注入预建动作流、校验并发布: {ws_n}/{act_n}",
            })

        # 注：后台任务 Step 5 单一归属阶段 3，不跨阶段重挂进阶段 4 readyTasks 以杜绝双次派发；
        # 其状态在 status/finalize 的 backgroundTasks 中只读透出，终态 advance 直接按回执收口，
        # 若确需失败重跑可运行 prepare --progress fields_refreshed 定点取回。

    # 保留目标工作表的完整设计，避免各步骤自行挑字段时丢失后续用途（Step 2b 环路分段任务保留本段裁剪视图）。
    worksheets_by_name = {w.get("name"): w for w in worksheets if isinstance(w, dict)}
    for task in tasks:
        if task["target"].get("type") == "worksheet" and not (task.get("planSlice") or {}).get("totalParts"):
            worksheet = worksheets_by_name.get(task["target"].get("name"))
            if worksheet is not None:
                task["planSlice"]["worksheet"] = worksheet
    orig_task_ids = [t["taskId"] for t in tasks]
    tasks = unique_task_paths(app_dir, tasks)
    # 若发生罕见任务文件名冲突重命名，按原 taskId -> 新 taskId 精准同步 Step 2b 波次依赖 ID（兼容同表 p1/p2 分段）
    renamed_id_map = {
        old_id: t["taskId"]
        for old_id, t in zip(orig_task_ids, tasks)
        if old_id != t["taskId"]
    }
    if renamed_id_map:
        for t in tasks:
            dep_ids = t.get("dependsOnTaskIds")
            if isinstance(dep_ids, list) and dep_ids:
                t["dependsOnTaskIds"] = [renamed_id_map.get(d, d) for d in dep_ids]
    return tasks


def extract_h2_sections(md_text: str, keywords: List[str]) -> str:
    """从大型指南中按二级标题关键词提取指定章节，避免塞入数十 KB 无关内容。"""
    lines = md_text.splitlines(keepends=True)
    spans = []
    for idx, line in enumerate(lines):
        if line.startswith("## "):
            spans.append((idx, line.strip()))
    if not spans:
        return md_text
    selected = []
    for pos, (start, title) in enumerate(spans):
        end = spans[pos + 1][0] if pos + 1 < len(spans) else len(lines)
        if any(kw in title for kw in keywords):
            selected.extend(lines[start:end])
    return "".join(selected).strip() + "\n" if selected else md_text


def _slim_worksheet_list(ws_list: List[ Any ]) -> List[Dict[str, Any]]:
    """无损剥离下游（页面/助手/角色/工作流）无需使用的纯 UI 分段 Divider、栅格 layout、advancedSettings 与默认 false/空属性，保留关键结构元数据与选项 key/value。"""
    out = []
    for w in ws_list:
        if not isinstance(w, dict):
            continue
        w_copy = dict(w)
        raw_fields = w_copy.get("fields")
        if isinstance(raw_fields, list):
            slim_fields = []
            for f in raw_fields:
                if not isinstance(f, dict) or f.get("type") in ("Divider", "Section"):
                    continue
                sf: Dict[str, Any] = {
                    "id": f.get("id", ""),
                    "name": f.get("name", ""),
                    "type": f.get("type", ""),
                    "alias": f.get("alias", ""),
                }
                for flag in ("required", "isTitle", "isReadOnly", "isHidden", "isHiddenOnCreate", "isUnique"):
                    if f.get(flag) is True:
                        sf[flag] = True
                for meta_key in ("dataSource", "relationField", "sourceField"):
                    val = f.get(meta_key)
                    if isinstance(val, str) and val.strip():
                        sf[meta_key] = val.strip()
                raw_opts = f.get("options")
                if isinstance(raw_opts, list) and raw_opts:
                    slim_opts = []
                    for opt in raw_opts:
                        if isinstance(opt, dict):
                            if opt.get("isDelete") is True or opt.get("isDeleted") is True:
                                continue
                            o_entry: Dict[str, Any] = {}
                            if opt.get("key") is not None and opt.get("key") != "":
                                o_entry["key"] = opt["key"]
                            if opt.get("value") is not None and opt.get("value") != "":
                                o_entry["value"] = opt["value"]
                            if o_entry:
                                slim_opts.append(o_entry)
                        elif isinstance(opt, str) and opt.strip():
                            slim_opts.append(opt.strip())
                    if slim_opts:
                        sf["options"] = slim_opts
                if f.get("defaultValue"):
                    sf["defaultValue"] = f["defaultValue"]
                raw_cfg = f.get("config")
                if isinstance(raw_cfg, dict) and raw_cfg:
                    cfg = {k: v for k, v in raw_cfg.items() if k != "advancedSettings" and v not in (None, "", [], {})}
                    if cfg:
                        sf["config"] = cfg
                slim_fields.append(sf)
            w_copy["fields"] = slim_fields
        out.append(w_copy)
    return out


def _format_task_context_for_bundle(task_ctx_data: Dict[str, Any]) -> str:
    """将 taskContext 转为紧凑易读的 JSON 文本：对 worksheetContextSlice 与 contextSlice.worksheetFieldsByName 的字段条目采用单行 JSON 表示，避免展开撑爆分卷数。"""
    _INLINE_FIELD_REGISTRY.clear()
    ctx_copy = dict(task_ctx_data)
    ws_slice = ctx_copy.get("worksheetContextSlice")
    if isinstance(ws_slice, list):
        ctx_copy["worksheetContextSlice"] = _slim_worksheet_context_marker(ws_slice)
    elif isinstance(ws_slice, dict) and isinstance(ws_slice.get("worksheets"), list):
        ws_dict = dict(ws_slice)
        ws_dict["worksheets"] = _slim_worksheet_context_marker(ws_slice["worksheets"])
        ctx_copy["worksheetContextSlice"] = ws_dict

    inner_ctx = ctx_copy.get("contextSlice")
    if isinstance(inner_ctx, dict) and isinstance(inner_ctx.get("worksheetFieldsByName"), dict):
        inner_copy = dict(inner_ctx)
        compact_preview: Dict[str, Any] = {}
        for wname, flist in inner_ctx["worksheetFieldsByName"].items():
            if isinstance(flist, list):
                markers = []
                for f in flist:
                    idx = len(_INLINE_FIELD_REGISTRY)
                    _INLINE_FIELD_REGISTRY.append(json.dumps(f, ensure_ascii=False))
                    markers.append(f"__INLINE_FIELD_{idx}__")
                compact_preview[wname] = markers
            else:
                compact_preview[wname] = flist
        inner_copy["worksheetFieldsByName"] = compact_preview
        ctx_copy["contextSlice"] = inner_copy

    dumped = json.dumps(ctx_copy, ensure_ascii=False, indent=2)
    # 将标记占位符还原为单行字段 JSON
    return _restore_inline_field_markers(dumped)


_INLINE_FIELD_REGISTRY: List[str] = []


def _slim_worksheet_context_marker(ws_list: List[Any]) -> List[Dict[str, Any]]:
    slimmed = _slim_worksheet_list(ws_list)
    for w in slimmed:
        fields = w.get("fields")
        if isinstance(fields, list):
            markers = []
            for f in fields:
                idx = len(_INLINE_FIELD_REGISTRY)
                _INLINE_FIELD_REGISTRY.append(json.dumps(f, ensure_ascii=False))
                markers.append(f"__INLINE_FIELD_{idx}__")
            w["fields"] = markers
    return slimmed


def _restore_inline_field_markers(dumped: str) -> str:
    for idx, inline_json in enumerate(_INLINE_FIELD_REGISTRY):
        dumped = dumped.replace(f'"__INLINE_FIELD_{idx}__"', inline_json)
    _INLINE_FIELD_REGISTRY.clear()
    return dumped


def compile_task_bundles(
    app_dir: str,
    skill_root: str,
    task_def: Dict[str, Any],
    task_ctx_data: Dict[str, Any],
    max_lines: int = 700,
    max_bytes: int = 41000,
) -> List[str]:
    """
    复刻线上 MDAgentService 的 inline:true 预编译机制：
    将 stepFile (SOP) + 必读 references 全文 + taskContext 数据打包为 .build/task-bundles/{taskId}*.md，
    按行数和字节数无损分卷，供执行器按宿主读取能力读取。
    """
    bundle_dir = os.path.join(app_dir, ".build", "task-bundles")
    os.makedirs(bundle_dir, exist_ok=True)
    task_id = task_def["taskId"]
    step = str(task_def.get("step", ""))

    # 清理该 taskId 的历史分卷
    for fname in os.listdir(bundle_dir):
        if fname == f"{task_id}.md" or fname.startswith(f"{task_id}.part"):
            try:
                os.remove(os.path.join(bundle_dir, fname))
            except OSError:
                pass

    step_rel = task_def["stepFile"]
    step_text = load_text(os.path.join(skill_root, step_rel))
    ctx_json_str = _format_task_context_for_bundle(task_ctx_data)

    app_id_val = task_ctx_data.get("contextSlice", {}).get("appId", "")
    receipt_contract = load_text(os.path.join(skill_root, "build", "OUTPUT_CONTRACT.md"))
    acceptance_rules = extract_h2_sections(receipt_contract, ["派发与回执共用的本步验收规则"])
    sections: List[str] = [
        f"# 预编译任务执行包：{task_def.get('taskName', task_id)}\n\n"
        f"- **Task ID**: `{task_id}` | **Step**: `{step}` | **Run ID**: `{task_ctx_data.get('runId', '')}`\n"
        f"- **MCP Server**: `{task_ctx_data.get('mcpServer', '')}` | **当前目标 `appId`**: `{app_id_val}`\n"
        f"- **准许工具白名单 (`allowedTools`)**: `{json.dumps(task_ctx_data.get('allowedTools', []), ensure_ascii=False)}`\n"
        f"- **回执落盘路径 (`receiptPath`)**: `{task_ctx_data.get('receiptPath', '')}`\n"
        "- **执行范围**：Plan 给出本步的业务目标、对象和用户明确的取舍。开工前读齐任务包中的领域规范正文，结合真实字段、用途与状态落实适用条款。Plan 未逐项列出的配置也按规范补全；区分必须、默认、按需及例外，新增业务政策或权限仍以用户授权为准。\n"
        f"- **接口调用**：配置目标依领域规范确定，参数和可用能力以当前服务的实时 MCP Schema 为准；内联工具或首轮按 `allowedTools` 一次性并行加载齐后结合本包规范调用（严禁逐个串行试探，无需额外读取 `HOST_ADAPTER.md` 或外部规范；本地文件懒加载宿主遇超长单行 Schema 截断时，可用偏移量续读或对该已知单文件做 1 次精准关键字定位；**若宿主把深层 `properties`/`$defs` 折叠为空壳且无本地 `.json` 可读，直接结合本包规范与高频键名构造最小合法参数调 1 次 MCP 工具，按精确报错一次修正**；**绝对禁止翻找客户端 `traces/` 日志、绝对禁止读取本机配置提取 PAT 用 `curl` 直连远端 MCP、严禁跨目录 `find` 搜索外部 `.json` 或多轮拆解**）。写入限于本步白名单，必要时只读核对。应用内调用显式携带 `appId`（`{app_id_val}`）。分卷读取及 Schema 定位遵循 `{os.path.join(skill_root, 'HOST_ADAPTER.md')}`。\n"
        "- **完成与续作**：子代理为短平快原子执行器，**严禁调用 `TaskCreate` / `TaskUpdate` / `TodoWrite` 自建进度清单**。保留规划类型及已建 ID，用写入结果或定向回读核对核心配置。在现有回执记录具体证据及有影响的缺项；已有对象在原对象补齐，续作先核对 previousReceipt 和线上状态。回执写入 `receiptPath` 后直接输出简短总结并结束当前轮次，切勿调用 `send_message` 等跨代理通信工具向父会话发送消息。\n\n"
        f"{acceptance_rules}\n"
        f"---\n\n## [1] 步骤执行 SOP (`{step_rel}`)\n\n{step_text.strip()}\n\n"
    ]

    plan_slice = task_def.get("planSlice") or {}
    ctx_slice = task_def.get("contextSlice") or {}
    plan_dump = json.dumps(plan_slice, ensure_ascii=False).lower()
    ref_rel_list = task_def.get("references") or []
    # 示例规范含写入所需的资源表，置于全应用字段清单之前。
    context_section = f"专属任务上下文数据 (`taskContext`)\n\n```json\n{ctx_json_str}\n```\n"
    if step != "5":
        sections[0] += f"---\n\n## [2] {context_section}"
    for idx, ref_rel in enumerate(ref_rel_list, start=2 if step == "5" else 3):
        # Step 2a 若不涉及自定义自由字段，无需内联 custom-field-spec（避免颜色如 #3054eb 误命中子串 "54"）
        if step == "2a" and "custom-field-spec" in ref_rel:
            if not any(k in plan_dump for k in ("customfield", "customwidget", "自由字段", "自定义字段", "(48)", "(54)", ":48", ":54")):
                continue
        if step == "3" and ref_rel.endswith("hap-domain-custom-action-spec.md"):
            if not plan_slice.get("customActions"):
                continue
        ref_text = load_text(os.path.join(skill_root, ref_rel))
        if not ref_text:
            continue
        if step == "2b" and ref_rel.endswith("hap-domain-worksheet-spec.md"):
            ref_text = extract_h2_sections(ref_text, [
                "字段通用控制属性与约束", "特殊字段配置说明", "Layout 12",
                "Relation 跨表关联字段规范", "关联衍生控件规范",
            ])
        # Step 8 角色权限只需 hap-app-design-guide 中的角色与外部门户章节
        elif step == "8" and ref_rel.endswith("hap-app-design-guide.md"):
            ref_text = extract_h2_sections(ref_text, ["角色权限", "外部门户"])
        sections.append(f"---\n\n## [{idx}] 必读领域规范全文 (`{ref_rel}`)\n\n{ref_text.strip()}\n")

    if step == "5":
        sections.append(f"---\n\n## [{len(sections) + 1}] {context_section}")

    full_lines = ("\n".join(sections)).splitlines(keepends=True)

    # 按行数与 UTF-8 字节数双重安全阈值切分分卷
    chunks: List[List[str]] = []
    cur_lines: List[str] = []
    cur_bytes = 0
    header_reserve_bytes = 350

    for line in full_lines:
        lb = len(line.encode("utf-8"))
        if cur_lines and (len(cur_lines) + 1 > max_lines or cur_bytes + lb + header_reserve_bytes > max_bytes):
            chunks.append(cur_lines)
            cur_lines = []
            cur_bytes = 0
        cur_lines.append(line)
        cur_bytes += lb
    if cur_lines:
        chunks.append(cur_lines)

    out_paths: List[str] = []
    total_parts = len(chunks)
    for i, ch in enumerate(chunks, start=1):
        if total_parts == 1:
            p = os.path.join(bundle_dir, f"{task_id}.md")
            banner = "> **[完整单卷 1/1]** 本文件已内联 SOP、专属数据与全部必读规范正文，无需额外读取外部参考文档。\n\n"
            footer = "\n\n<!-- END OF BUNDLE (1/1): 本文件已完整结束，勿用 offset 续读 -->\n"
        else:
            p = os.path.join(bundle_dir, f"{task_id}.part{i}.md")
            banner = f"> **[预编译任务包 分卷 {i}/{total_parts}]** 按宿主适配的读取方式读齐全部 {total_parts} 卷后执行。\n\n"
            if i < total_parts:
                footer = f"\n\n<!-- END OF PART {i}/{total_parts}: 本卷已完整结束，勿用 offset 续读，直接读取 {task_id}.part{i + 1}.md -->\n"
            else:
                footer = f"\n\n<!-- END OF PART {i}/{total_parts}: 全部 {total_parts} 卷已完整结束，勿用 offset 续读 -->\n"
        with open(p, "w", encoding="utf-8") as f:
            f.write(banner + "".join(ch) + footer)
        out_paths.append(p)

    return out_paths


def cmd_init(app_dir: str, skill_dir: str, mcp_server: str) -> Dict[str, Any]:
    app_dir = os.path.abspath(app_dir)
    if not isinstance(mcp_server, str) or not mcp_server.strip():
        raise ValueError("init 必须指定入口已选定的 --mcp-server。")
    mcp_server = mcp_server.strip()
    run_path = os.path.join(app_dir, ".build", "run.json")
    if os.path.exists(run_path):
        existing = require_run(app_dir)
        if existing["mcpServer"] != mcp_server:
            raise ValueError(f"工程环境为 {existing['mcpServer']}，与本次选择不一致；请使用对应工程，不能覆盖原环境。")
        return {"runId": existing["runId"], "executionMode": "subagent_required",
                "initialized": False, "reused": True, "buildDir": os.path.dirname(run_path)}
    build_dir = os.path.dirname(run_path)
    if os.path.isdir(build_dir) and any(files for _, _, files in os.walk(build_dir)):
        raise ValueError("已有构建产物但缺少 run.json；请核对并恢复原批次，禁止重新初始化后重复写入。")
    # 若位于 .hap-copilot/ 隐藏工作目录内，自动写入 .gitignore 防止污染宿主仓库
    parts = app_dir.split(os.sep)
    if ".hap-copilot" in parts:
        idx = parts.index(".hap-copilot")
        hidden_root = os.sep.join(parts[: idx + 1]) or os.sep
        os.makedirs(hidden_root, exist_ok=True)
        gi_path = os.path.join(hidden_root, ".gitignore")
        if not os.path.exists(gi_path):
            with open(gi_path, "w", encoding="utf-8") as f:
                f.write("*\n")
    build_dir = os.path.join(app_dir, ".build")
    os.makedirs(os.path.join(build_dir, "task-context"), exist_ok=True)
    os.makedirs(os.path.join(build_dir, "task-bundles"), exist_ok=True)
    os.makedirs(os.path.join(build_dir, "receipts"), exist_ok=True)
    os.makedirs(os.path.join(build_dir, "artifacts"), exist_ok=True)

    run_id = f"build-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:12]}"
    run_data = {
        "runId": run_id,
        "appDir": app_dir,
        "skillDir": os.path.abspath(skill_dir),
        "mcpServer": mcp_server,
        "executionMode": "subagent_required",
        "createdAt": datetime.datetime.now().isoformat(),
        "status": "active",
    }
    save_json(os.path.join(build_dir, "run.json"), run_data)
    return {
        "runId": run_id,
        "executionMode": "subagent_required",
        "initialized": True,
        "buildDir": build_dir,
    }


def cmd_prepare(app_dir: str, progress: Optional[str], include_pending_capacity: bool = True) -> Dict[str, Any]:
    app_dir = os.path.abspath(app_dir)
    skill_root = get_skill_root()
    context = load_json(os.path.join(app_dir, "hap-context.json")) or {}
    run_data = require_run(app_dir)
    run_id = run_data.get("runId", "")
    registry = load_json(os.path.join(app_dir, ".build", "dispatch-registry.json")) or {}

    current_progress = progress or context.get("progress", "")
    stage = current_progress if current_progress else "step1"

    all_tasks = get_stage_tasks_definitions(app_dir, stage)
    ready_tasks = []
    running_tasks = []
    pending_capacity_tasks = []
    waiting_dependency_tasks = []
    completed_task_ids = []
    blocked_tasks = []
    failed_task_ids = []

    task_states: Dict[str, Tuple[str, str]] = {}
    for t in all_tasks:
        task_id = t["taskId"]
        abs_receipt = os.path.join(app_dir, t["receiptPath"])
        state, issue = task_state(abs_receipt, task_id, run_id, registry.get(task_id, {}), t.get("target"))
        task_states[task_id] = (state, issue)
        if state == "succeeded":
            completed_task_ids.append(task_id)

    completed_set = set(completed_task_ids)

    for t in all_tasks:
        task_id = t["taskId"]
        abs_receipt = os.path.join(app_dir, t["receiptPath"])
        state, issue = task_states[task_id]
        if state == "blocked":
            blocked_tasks.append({"taskId": task_id, "receiptPath": abs_receipt, "reason": issue})
            continue
        if state == "succeeded":
            continue
        if state == "running":
            running_tasks.append(task_id)
            continue
        dep_ids = [d for d in (t.get("dependsOnTaskIds") or []) if isinstance(d, str) and d]
        unmet_deps = [d for d in dep_ids if d not in completed_set]
        if unmet_deps:
            waiting_dependency_tasks.append({
                "taskId": task_id,
                "taskName": t.get("taskName", task_id),
                "waveIndex": t.get("waveIndex"),
                "waitingOn": unmet_deps,
            })
            continue
        if state == "failed":
            failed_task_ids.append(task_id)
        if state == "pending_capacity":
            pending_capacity_tasks.append(task_id)
            if not include_pending_capacity:
                continue
        abs_task_ctx = os.path.join(app_dir, t["taskContextPath"])
        ref_rel_list = t.get("references") or ([t["primaryRef"]] if t.get("primaryRef") else [])
        abs_refs = [os.path.join(skill_root, r) for r in ref_rel_list]
        allowed_tools = t.get("allowedTools", [])
        host_adapter = os.path.join(skill_root, "HOST_ADAPTER.md")
        source_files = {
            "plan": os.path.join(app_dir, "hap-plan.json"),
            "context": os.path.join(app_dir, "hap-context.json"),
            "worksheetContext": os.path.join(app_dir, "worksheetContext.json"),
            "receipts": os.path.join(app_dir, ".build", "receipts"),
            "artifacts": os.path.join(app_dir, ".build", "artifacts"),
        }

        task_ctx_data = {
            "taskId": task_id,
            "taskName": t.get("taskName", task_id),
            "runId": run_id,
            "step": t["step"],
            "target": t["target"],
            "mcpServer": run_data["mcpServer"],
            "stepFile": os.path.join(skill_root, t["stepFile"]),
            "hostAdapter": host_adapter,
            "sourceFiles": source_files,
            "references": abs_refs,
            "allowedTools": allowed_tools,
            "receiptPath": abs_receipt,
            "planSlice": t.get("planSlice", {}),
            "contextSlice": t.get("contextSlice", {}),
            "worksheetContextSlice": t.get("worksheetContextSlice", {}),
        }
        if state == "failed" and os.path.exists(abs_receipt):
            task_ctx_data["previousReceipt"] = load_json(abs_receipt)
        save_json(abs_task_ctx, task_ctx_data)

        bundle_files = compile_task_bundles(app_dir, skill_root, t, task_ctx_data)
        ready_entry = {
            "taskId": task_id,
            "taskName": t.get("taskName", task_id),
            "step": t["step"],
            "stepFile": os.path.join(skill_root, t["stepFile"]),
            "primaryRef": abs_refs[0] if abs_refs else "",
            "references": abs_refs,
            "bundleFiles": bundle_files,
            "hostAdapter": host_adapter,
            "sourceFiles": source_files,
            "allowedTools": allowed_tools,
            "taskContext": abs_task_ctx,
            "receiptPath": abs_receipt,
            "isBackground": t.get("isBackground", False),
            "desc": t.get("desc", ""),
            "resume": state == "failed",
        }
        if t.get("waveIndex") is not None:
            ready_entry["waveIndex"] = t["waveIndex"]
        ready_tasks.append(ready_entry)

    blocking_ids = [t["taskId"] for t in all_tasks if not t.get("isBackground", False)]
    can_advance = all(tid in completed_task_ids for tid in blocking_ids)

    manifest_data = {
        "stage": stage,
        "currentProgress": current_progress,
        "totalTasks": len(all_tasks),
        "readyCount": len(ready_tasks),
        "runningCount": len(running_tasks),
        "pendingCapacityCount": len(pending_capacity_tasks),
        "waitingDependencyCount": len(waiting_dependency_tasks),
        "completedCount": len(completed_task_ids),
        "failedCount": len(failed_task_ids),
        "blockedCount": len(blocked_tasks),
        "updatedAt": datetime.datetime.now().isoformat(),
    }
    save_json(os.path.join(app_dir, ".build", "task-manifest.json"), manifest_data)

    result: Dict[str, Any] = {
        "runId": run_id,
        "progress": current_progress,
        "stage": stage,
        "totalExpected": len(all_tasks),
        "readyTaskCount": len(ready_tasks),
        "runningTaskCount": len(running_tasks),
        "pendingCapacityCount": len(pending_capacity_tasks),
        "waitingDependencyCount": len(waiting_dependency_tasks),
        "waitingDependencyTasks": waiting_dependency_tasks,
        "completedCount": len(completed_task_ids),
        "failedCount": len(failed_task_ids),
        "blockedCount": len(blocked_tasks),
        "failedTaskIds": failed_task_ids,
        "blockedTasks": blocked_tasks,
        "canAdvance": can_advance,
        "readyTasks": ready_tasks,
        "sourceFiles": {
            "plan": os.path.join(app_dir, "hap-plan.json"),
            "context": os.path.join(app_dir, "hap-context.json"),
            "receipts": os.path.join(app_dir, ".build", "receipts"),
        },
    }
    if waiting_dependency_tasks and ready_tasks:
        cur_waves = sorted({r["waveIndex"] for r in ready_tasks if r.get("waveIndex") is not None})
        wave_tag = f"第 {cur_waves[0]} 波" if cur_waves else "当前波次"
        result["waveHint"] = (
            f"当前释放 {wave_tag}（{len(ready_tasks)} 项单表并发），尚有 {len(waiting_dependency_tasks)} 项依赖前置波次；"
            f"本波全部完成后再次运行 prepare（或直接执行 finalize --advance-and-prepare）自动释放下一波。"
        )
    if stage in ("fields_refreshed", "phase3_configs", "page_shells_created", "phase3"):
        plan = load_json(os.path.join(app_dir, "hap-plan.json")) or {}
        result["sortAppItemsHints"] = build_sort_app_items_hints(plan, context)
    return result


def build_sort_app_items_hints(plan: Dict[str, Any], context: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    为 Step 7 导航排序做 100% 确定性的结构预组装（不做关键词语义猜表）：
    - 按 navGroups 聚合每个分组的真实 sectionId 与各应用项真实 ID（省去 get_app_info）；
    - 按确定性结构预排 suggestedItemIds：customPages 置顶 -> worksheets（保持 Plan 顺序，
      并把同组 subTable 自动紧排在 parentWorksheet 正后方）-> aiAssistants 置尾；
    - 仅输出含 >= 2 个有效真实 ID 的分组，供主调度器核对普通表业务动线后直接调用 sort_app_items。
    """
    sec_id_by_name = context.get("sectionIdByName") or {}
    ws_id_by_name = context.get("worksheetIdByName") or {}
    page_id_by_name = context.get("customPageIdByName") or {}
    bot_id_by_name = context.get("chatbotIdByName") or {}

    nav_groups: List[str] = []
    seen_groups = set()
    for g in plan.get("navGroups") or []:
        if isinstance(g, str) and g and g not in seen_groups:
            nav_groups.append(g)
            seen_groups.add(g)
    for bucket in (plan.get("customPages") or [], plan.get("worksheets") or [], plan.get("aiAssistants") or []):
        for obj in bucket:
            if isinstance(obj, dict):
                g = obj.get("groupName")
                if isinstance(g, str) and g and g not in seen_groups:
                    nav_groups.append(g)
                    seen_groups.add(g)

    hints: List[Dict[str, Any]] = []
    for g in nav_groups:
        sec_id = sec_id_by_name.get(g, "")
        if not sec_id:
            continue
        ordered: List[Dict[str, Any]] = []
        seen_ids = set()

        def _append_item(item_id: str, name: str, kind: str, parent_ws: str = "") -> None:
            if not item_id or item_id in seen_ids:
                return
            seen_ids.add(item_id)
            entry: Dict[str, Any] = {"id": item_id, "name": name, "kind": kind}
            if parent_ws:
                entry["parentWorksheet"] = parent_ws
            ordered.append(entry)

        # 1. 自定义页面置顶（dashboard / workspace，保持 Plan 顺序）
        for page in plan.get("customPages") or []:
            if isinstance(page, dict) and page.get("groupName") == g:
                pname = page.get("name", "")
                _append_item(page_id_by_name.get(pname, ""), pname, page.get("type") or "customPage")

        # 2. 工作表：保持 Plan 顺序，但把同组 subTable 紧贴在其 parentWorksheet 正后方
        group_ws = [w for w in (plan.get("worksheets") or []) if isinstance(w, dict) and w.get("groupName") == g]
        group_ws_names = {w.get("name", "") for w in group_ws}
        subtables_by_parent: Dict[str, List[Dict[str, Any]]] = {}
        attached_subs = set()
        for w in group_ws:
            if w.get("worksheetType") == "subTable":
                p_name = w.get("parentWorksheet", "")
                if p_name and p_name in group_ws_names and p_name != w.get("name", ""):
                    subtables_by_parent.setdefault(p_name, []).append(w)
                    attached_subs.add(w.get("name", ""))
        for w in group_ws:
            wname = w.get("name", "")
            if wname in attached_subs:
                continue
            wkind = "subTable" if w.get("worksheetType") == "subTable" else "worksheet"
            _append_item(ws_id_by_name.get(wname, ""), wname, wkind, w.get("parentWorksheet", "") if wkind == "subTable" else "")
            for sub in subtables_by_parent.get(wname, []):
                sname = sub.get("name", "")
                _append_item(ws_id_by_name.get(sname, ""), sname, "subTable", wname)

        # 3. AI 助手置尾（保持 Plan 顺序）
        for bot in plan.get("aiAssistants") or []:
            if isinstance(bot, dict) and bot.get("groupName") == g:
                bname = bot.get("name", "")
                _append_item(bot_id_by_name.get(bname, ""), bname, "aiAssistant")

        if len(ordered) >= 2:
            hints.append({
                "sectionId": sec_id,
                "sectionName": g,
                "items": ordered,
                "suggestedItemIds": [it["id"] for it in ordered],
            })
    return hints


def _apply_dispatch_entry(
    app_dir: str,
    run_id: str,
    registry: Dict[str, Any],
    task_id: str,
    agent_id: str,
    status: str,
    reason: str = "",
) -> Dict[str, Any]:
    resume_version = ""
    receipt_path = os.path.join(app_dir, ".build", "receipts", task_id + ".json")
    if status == "running":
        previous_state, _ = task_state(receipt_path, task_id, run_id, registry.get(task_id, {}))
        if previous_state == "failed" and registry.get(task_id, {}).get("agentId") and os.path.exists(receipt_path):
            resume_version = receipt_version(receipt_path)
        elif previous_state == "running" and registry.get(task_id, {}).get("agentId") == agent_id:
            resume_version = registry[task_id].get("resumeReceiptVersion", "")
    registry[task_id] = {
        "taskId": task_id,
        "agentId": agent_id,
        "runId": run_id,
        "status": status,
        "reason": reason,
        "timestamp": datetime.datetime.now().isoformat(),
    }
    if resume_version:
        registry[task_id]["resumeReceiptVersion"] = resume_version
    return {"taskId": task_id, "status": status, "agentId": agent_id, "recorded": True}


def cmd_record_dispatch(app_dir: str, task_id: str, agent_id: str, status: str, reason: str = "") -> Dict[str, Any]:
    app_dir = os.path.abspath(app_dir)
    run_data = require_run(app_dir)
    record_file = os.path.join(app_dir, ".build", "dispatch-registry.json")
    registry = load_json(record_file) or {}
    entry = _apply_dispatch_entry(app_dir, run_data.get("runId", ""), registry, task_id, agent_id, status, reason)
    save_json(record_file, registry)
    return entry


def cmd_record_dispatches_batch(
    app_dir: str,
    pairs: List[Tuple[str, str]],
    status: str = "running",
    reason: str = "",
) -> Dict[str, Any]:
    if not pairs:
        raise ValueError("批量 dispatched 至少需要 1 组 taskId=agentId。")
    app_dir = os.path.abspath(app_dir)
    run_data = require_run(app_dir)
    run_id = run_data.get("runId", "")
    record_file = os.path.join(app_dir, ".build", "dispatch-registry.json")
    registry = load_json(record_file) or {}
    recorded_items = []
    for task_id, agent_id in pairs:
        tid = task_id.strip() if isinstance(task_id, str) else ""
        aid = agent_id.strip() if isinstance(agent_id, str) else ""
        if not tid or not aid:
            raise ValueError(f"dispatched 项缺少有效的 taskId 或 agentId：{task_id!r}={agent_id!r}")
        recorded_items.append(_apply_dispatch_entry(app_dir, run_id, registry, tid, aid, status, reason))
    save_json(record_file, registry)
    return {"recorded": True, "count": len(recorded_items), "items": recorded_items}


def _parse_dispatch_items(items: Optional[List[str]], items_json: str) -> List[Tuple[str, str]]:
    pairs: List[Tuple[str, str]] = []
    if items:
        for raw in items:
            if not isinstance(raw, str) or "=" not in raw:
                raise ValueError(f"--items 项格式必须为 taskId=agentId，收到：{raw!r}")
            tid, aid = raw.split("=", 1)
            if not tid.strip() or not aid.strip():
                raise ValueError(f"--items 项 taskId 与 agentId 均不能为空，收到：{raw!r}")
            pairs.append((tid.strip(), aid.strip()))
    if items_json and items_json.strip():
        try:
            parsed = json.loads(items_json)
        except Exception as exc:
            raise ValueError(f"--items-json 不是合法 JSON：{exc}") from exc
        if isinstance(parsed, dict):
            for k, v in parsed.items():
                if not isinstance(k, str) or not isinstance(v, str) or not k.strip() or not v.strip():
                    raise ValueError(f"--items-json 对象键值必须为非空字符串：{k!r}: {v!r}")
                pairs.append((k.strip(), v.strip()))
        elif isinstance(parsed, list):
            for entry in parsed:
                if not isinstance(entry, dict):
                    raise ValueError("--items-json 数组元素必须为包含 taskId 与 agentId 的对象。")
                tid = entry.get("taskId")
                aid = entry.get("agentId")
                if not isinstance(tid, str) or not isinstance(aid, str) or not tid.strip() or not aid.strip():
                    raise ValueError(f"--items-json 元素缺少非空 taskId/agentId：{entry!r}")
                pairs.append((tid.strip(), aid.strip()))
        else:
            raise ValueError("--items-json 必须为 JSON 对象或数组。")
    return pairs


def cmd_reset_task(app_dir: str, task_id: str) -> Dict[str, Any]:
    """核实线上状态后，安全归档损坏/阻塞的异常回执并解除死锁，使该任务重新进入 readyTasks。"""
    app_dir = os.path.abspath(app_dir)
    require_run(app_dir)
    receipt_path = os.path.join(app_dir, ".build", "receipts", task_id + ".json")
    archived_path = ""
    if os.path.exists(receipt_path):
        archive_dir = os.path.join(app_dir, ".build", "archived-receipts")
        os.makedirs(archive_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        archived_path = os.path.join(archive_dir, f"{task_id}.{ts}.bak")
        os.replace(receipt_path, archived_path)

    record_file = os.path.join(app_dir, ".build", "dispatch-registry.json")
    registry = load_json(record_file) or {}
    if task_id in registry:
        del registry[task_id]
        save_json(record_file, registry)

    return {"taskId": task_id, "reset": True, "archivedReceipt": archived_path}


def cmd_validate_plan(app_dir: str) -> Dict[str, Any]:
    """构建前静态检查 hap-plan.json 的主从子表闭环、导航分组覆盖及自定义动作人工输入入口完整性。"""
    app_dir = os.path.abspath(app_dir)
    plan_path = os.path.join(app_dir, "hap-plan.json")
    plan = load_json(plan_path)
    if not isinstance(plan, dict):
        raise ValueError(f"未找到合法的 hap-plan.json：{plan_path}")

    errors: List[str] = []
    warnings: List[str] = []

    worksheets = [w for w in (plan.get("worksheets") or []) if isinstance(w, dict)]
    ws_by_name = {w.get("name", ""): w for w in worksheets if w.get("name")}
    nav_groups = set(plan.get("navGroups") or plan.get("sections") or [])

    # 1. 导航分组覆盖检查（子表不独立占顶层导航项，随主表归组）
    if nav_groups:
        for obj_kind, items in (
            ("工作表", [w for w in worksheets if w.get("worksheetType") != "subTable"]),
            ("自定义页面", [p for p in (plan.get("customPages") or []) if isinstance(p, dict)]),
            ("AI助手", [b for b in (plan.get("aiAssistants") or plan.get("chatbots") or []) if isinstance(b, dict)]),
        ):
            for it in items:
                grp = it.get("groupName") or it.get("navGroup") or it.get("section") or ""
                if grp and grp not in nav_groups:
                    errors.append(f"{obj_kind} [{it.get('name')}] 的分组 [{grp}] 未在顶层 navGroups 中声明。")

    # 2. 主从子表双向挂载闭环检查 & 非法伪文本类型 (Textarea/LongText) 检查
    for ws in worksheets:
        ws_name = ws.get("name", "")
        for f_str in (ws.get("fields") or ws.get("customFields") or []):
            if isinstance(f_str, str):
                for bad_t in ("Textarea", "LongText", "MultilineText"):
                    if f"({bad_t})" in f_str or f"({bad_t}:" in f_str:
                        errors.append(
                            f"工作表 [{ws_name}] 的字段 [{f_str}] 使用了非法类型 {bad_t}：明道云单行与多行纯文本统一使用 (Text)，富文本使用 (RichText)。"
                        )
        if ws.get("worksheetType") == "subTable":
            parent_name = ws.get("parentWorksheet", "")
            parent_ws = ws_by_name.get(parent_name)
            if not parent_name or not parent_ws:
                errors.append(f"子表 [{ws_name}] 缺少有效的主表 parentWorksheet（当前：{parent_name or '空'}）。")
            else:
                p_fields = [str(f) for f in (parent_ws.get("fields") or parent_ws.get("customFields") or [])]
                if not any(f"(SubTable:{ws_name})" in f for f in p_fields):
                    errors.append(f"子表 [{ws_name}] 未在主表 [{parent_name}] 的 fields 中声明 (SubTable:{ws_name}) 挂载字段。")
                for f_str in (ws.get("fields") or ws.get("customFields") or []):
                    if isinstance(f_str, str) and "(Relation:" in f_str:
                        rel_spec = f_str.split("(Relation:", 1)[1].rstrip(")")
                        rel_target, _ = _parse_relation_direction(rel_spec)
                        if rel_target == parent_name:
                            errors.append(
                                f"子表 [{ws_name}] 的字段 [{f_str}] 重复声明了回指主表 [{parent_name}] 的 Relation："
                                f"主表挂载 SubTable(bidirectional: true) 已自动绑定主子表关系，子表 fields 中严禁再声明回指主表的 Relation 字段。"
                            )

    # 2b. 跨表关联方向、Lookup 依赖、主子表 Rollup 与 uniqueIndexes 闭环预检
    bi_pairs: set = set()
    rel_dir_by_ws: Dict[str, Dict[str, Tuple[str, str]]] = {}
    select_like_types = {"SingleSelect", "MultipleSelect", "Dropdown", "Department", "Relation", "Cascader"}
    for ws in worksheets:
        ws_name = ws.get("name", "")
        raw_fields = [str(f) for f in (ws.get("fields") or ws.get("customFields") or [])]
        rel_dirs: Dict[str, Tuple[str, str]] = {}
        declared_types: Dict[str, str] = {}
        has_subtable = False
        has_rollup = False
        for f in raw_fields:
            fname_parsed, spec_parsed = _split_compact_field(f)
            if fname_parsed and spec_parsed:
                declared_types[fname_parsed] = spec_parsed.split(":", 1)[0].strip()
            if "(SubTable:" in f:
                has_subtable = True
            if "(Rollup:" in f:
                has_rollup = True
            if "(Relation:" in f:
                fname, spec = _split_compact_field(f)
                rel_body = spec[len("Relation:"):] if spec.startswith("Relation:") else f.split("(Relation:", 1)[1].rstrip(")")
                target, direction = _parse_relation_direction(rel_body)
                rel_dirs[fname] = (target, direction)
                if direction == "bi" and target:
                    bi_pairs.add((ws_name, target))
        rel_dir_by_ws[ws_name] = rel_dirs
        if has_subtable and not has_rollup:
            warnings.append(f"工作表 [{ws_name}] 声明了 SubTable 子表但未规划任何 Rollup 汇总字段，建议补充总金额/总数量汇总。")
        for f in raw_fields:
            if "(Lookup:" in f:
                lname, lspec = _split_compact_field(f)
                lbody = lspec[len("Lookup:"):] if lspec.startswith("Lookup:") else f.split("(Lookup:", 1)[1].rstrip(")")
                rel_ref = lbody.split(".", 1)[0].strip()
                if rel_ref in rel_dirs and rel_dirs[rel_ref][1] == "reverse":
                    errors.append(
                        f"工作表 [{ws_name}] 的 Lookup 字段 [{lname}] 依赖了标记为 :reverse 的被动关联 [{rel_ref}]："
                        f"新建关系时必须由使用 Lookup 的单条端主动声明 :bi 或 :uni（对端改为 :reverse），避免并发竞态漏建。"
                    )
        raw_uidxs = ws.get("uniqueIndexes")
        if raw_uidxs is not None:
            if not isinstance(raw_uidxs, list):
                errors.append(f"工作表 [{ws_name}] 的 uniqueIndexes 必须为二维字符串数组（如 [[\"编号\"]] 或 []）。")
            else:
                for uidx in raw_uidxs:
                    if not isinstance(uidx, list) or not uidx or not all(isinstance(c, str) and c.strip() for c in uidx):
                        errors.append(f"工作表 [{ws_name}] 的 uniqueIndexes 存在非法条目 [{uidx}]，每项须为非空字段名数组。")
                        continue
                    select_cols = [c.strip() for c in uidx if declared_types.get(c.strip()) in select_like_types]
                    if len(select_cols) > 1:
                        errors.append(
                            f"工作表 [{ws_name}] 的唯一索引 {uidx} 包含 {len(select_cols)} 个选择/关联类字段 ({select_cols})，超出平台单索引最多 1 个 select 类字段的限制。"
                        )
        raw_rdefs = ws.get("relationDefaults")
        if raw_rdefs is not None:
            if not isinstance(raw_rdefs, list):
                errors.append(f"工作表 [{ws_name}] 的 relationDefaults 必须为对象数组。")
            else:
                for rdef in raw_rdefs:
                    fname = str((rdef or {}).get("name") or (rdef or {}).get("field") or "").strip() if isinstance(rdef, dict) else ""
                    dv_list = (rdef or {}).get("defaultValue") if isinstance(rdef, dict) else None
                    if not fname or not isinstance(dv_list, list) or not dv_list:
                        errors.append(f"工作表 [{ws_name}] 的 relationDefaults 存在非法条目 [{rdef}]，每项须含接收字段 name 与非空 defaultValue 数组。")
                        continue
                    if declared_types and fname not in declared_types:
                        errors.append(f"工作表 [{ws_name}] 的 relationDefaults 接收字段 [{fname}] 未在本表 fields 中声明为基础字段。")
                    for dv in dv_list:
                        if isinstance(dv, dict) and dv.get("source") == "relation":
                            rel_f = str(dv.get("relationField") or "").strip()
                            if not rel_f or (rel_dirs and rel_f not in rel_dirs):
                                errors.append(
                                    f"工作表 [{ws_name}] 的 relationDefaults 字段 [{fname}] 引用了未在本表声明的关联字段 [{rel_f or '空'}]。"
                                )

    for ws_name, rel_dirs in rel_dir_by_ws.items():
        for fname, (target, direction) in rel_dirs.items():
            if direction == "reverse" and target and target in ws_by_name and (target, ws_name) not in bi_pairs:
                errors.append(
                    f"工作表 [{ws_name}] 的关联字段 [{fname}] 声明为指向 [{target}] 的 :reverse 被动关联，"
                    f"但对端表 [{target}] 未声明指回 [{ws_name}] 的配对 :bi 主动关联（严禁用 :uni 配对或悬空 :reverse）。"
                )

    reported_bi = set()
    for src, dst in sorted(bi_pairs):
        if (dst, src) in bi_pairs and (min(src, dst), max(src, dst)) not in reported_bi:
            reported_bi.add((min(src, dst), max(src, dst)))
            errors.append(f"工作表 [{src}] 与 [{dst}] 双方均声明了 :bi 双向主动关联，违反单边声明铁律；请仅在单条/从属端保留 :bi，对端改为 :reverse。")

    # 3. 自定义动作类型与人工输入入口检查（拦截错把需填表操作设为 triggerWorkflow）
    action_groups: List[Tuple[str, Dict[str, Any]]] = []
    for ws in worksheets:
        ws_n = ws.get("name", "")
        for act in (ws.get("customActions") or ws.get("worksheetCustomActions") or []):
            if isinstance(act, dict):
                action_groups.append((ws_n, act))
    for grp in (plan.get("customActions") or plan.get("worksheetCustomActions") or []):
        if isinstance(grp, dict):
            ws_n = grp.get("worksheet", "")
            for act in (grp.get("actions") or []):
                if isinstance(act, dict):
                    action_groups.append((ws_n, act))

    forbidden_approval_btns = {"审批通过", "审批驳回", "审批否决", "同意审批", "拒绝审批"}
    input_signal_keywords = (
        "发起借阅", "申请续借", "续借", "登记异常", "登记损坏", "损坏", "遗失", "赔偿", "报修",
        "填写", "输入", "录入", "选择借阅人", "选择读者", "选择人员", "指派", "指定日期", "应还日期",
    )

    seen_actions = set()
    for ws_name, act in action_groups:
        act_name = str(act.get("name") or act.get("actionName") or "").strip()
        if not act_name:
            continue
        dedup_key = f"{ws_name}::{act_name}"
        if dedup_key in seen_actions:
            continue
        seen_actions.add(dedup_key)

        if act_name in forbidden_approval_btns:
            errors.append(f"工作表 [{ws_name}] 存在禁用动作按钮 [{act_name}]：审批通过/驳回必须由工作流 approval_block 处理，严禁拆成按钮。")

        act_type = str(act.get("type") or act.get("clickType") or "").strip()
        if act_type == "createRelatedRecord":
            target_ws = str(act.get("targetWorksheet") or "").strip()
            rel_field = str(act.get("relateFieldName") or "").strip()
            if not target_ws or not rel_field:
                errors.append(f"动作 [{ws_name}/{act_name}] (createRelatedRecord) 必须同时声明 targetWorksheet 与 relateFieldName。")
            else:
                if ws_by_name and target_ws not in ws_by_name:
                    errors.append(f"动作 [{ws_name}/{act_name}] 的 targetWorksheet [{target_ws}] 在 worksheets 中不存在。")
                src_ws = ws_by_name.get(ws_name)
                if src_ws:
                    s_fields = [str(f) for f in (src_ws.get("fields") or src_ws.get("customFields") or [])]
                    if not any(f.startswith(f"{rel_field}(Relation:") for f in s_fields):
                        errors.append(
                            f"动作 [{ws_name}/{act_name}] 引用的关联字段 [{rel_field}] 未在源表 [{ws_name}] 的 fields 中声明为 Relation 字段。"
                        )

        needs_wf = (act_type == "triggerWorkflow") or bool(act.get("runWorkflowAfterSubmit"))
        if needs_wf:
            hints = act.get("intentHints")
            if not isinstance(hints, list) or len(hints) == 0:
                errors.append(f"动作 [{ws_name}/{act_name}] 启用了工作流但缺少非空 intentHints 数组。")

        if act_type == "triggerWorkflow":
            combined_text = " ".join([
                act_name,
                str(act.get("description") or ""),
                json.dumps(act.get("intentHints") or [], ensure_ascii=False),
                json.dumps(act.get("requirements") or [], ensure_ascii=False),
            ])
            # 剔除否定/免输入表达（如“零人工输入”“无需现场填写”）及后台自动赋值定语，避免误触发人工输入警告
            sanitized_text = re.sub(
                r"(?:100%\s*)?(?:零|无|无需|不用|不需|无须|免|不)[^，。；,;！!\s]{0,8}(?:输入|填写|录入|选择|指派|弹窗|表单)",
                "",
                combined_text,
            )
            for benign_phrase in (
                "指派无人机", "指派设备", "指派车辆", "指派人员", "已指派", "所指派",
                "自动填写", "自动写入", "自动录入", "自动设置", "无需填写", "无需输入", "零输入",
            ):
                sanitized_text = sanitized_text.replace(benign_phrase, "")
            matched_kw = [kw for kw in input_signal_keywords if kw in sanitized_text]
            if matched_kw:
                warnings.append(
                    f"动作 [{ws_name}/{act_name}] 当前为 triggerWorkflow（无输入表单），但命中疑似需人工输入的语义（{'/'.join(matched_kw[:3])}）："
                    f"若操作时需现场选择人员、填写日期/金额/原因或异常类型，请改为 createRelatedRecord 或 updateCurrentRecord 并开启 runWorkflowAfterSubmit: true！"
                )

    # 4. 仅对同一表、不同动作的完整文本意图做保守比较：去掉各自动作名前缀，避免共用模板掩盖业务差异。
    intents: Dict[Tuple[str, Tuple[str, ...]], List[str]] = {}
    distinct_actions = set()
    for ws_name, act in action_groups:
        name = str(act.get("name") or act.get("actionName") or "").strip()
        key = (ws_name, name)
        if not ws_name or not name or key in distinct_actions:
            continue
        distinct_actions.add(key)
        hints = act.get("intentHints")
        if not isinstance(hints, list) or not hints:
            continue
        normalized = []
        for hint in hints:
            value = hint.get("label") if isinstance(hint, dict) else hint
            if not isinstance(value, str) or not value.strip():
                normalized = []
                break
            value = value.strip()
            if value.startswith(name):
                value = value[len(name):].lstrip(" ：:，,。;；-—\t\n")
            value = " ".join(value.split())
            if not value:
                normalized = []
                break
            normalized.append(value)
        if normalized:
            intents.setdefault((ws_name, tuple(normalized)), []).append(name)
    for (ws_name, _), names in intents.items():
        if len(names) > 1:
            warnings.append(f"工作表 [{ws_name}] 的动作 [{'/'.join(names)}] 去除动作名前缀后意图相同，请核对各自动作的状态、结果与权限。")

    # 5. 可选显式绑定只作提示，不改变旧方案与静态预检通过条件。
    for page in (plan.get("customPages") or []):
        if not isinstance(page, dict) or "viewBindings" not in page:
            continue
        bindings = page.get("viewBindings")
        if not isinstance(bindings, dict):
            warnings.append(f"页面 [{page.get('name', '')}] 的 viewBindings 应为组件名到工作表和视图的映射。")
            continue
        components = set()
        for component in page.get("components") or []:
            if isinstance(component, str) and component.endswith("(View)"):
                components.add(component[:-len("(View)")].strip())
        for component, binding in bindings.items():
            if not isinstance(binding, dict):
                warnings.append(f"页面 [{page.get('name', '')}] 组件 [{component}] 的视图绑定应包含 worksheet 和 view。")
                continue
            ws_name, view_name = binding.get("worksheet"), binding.get("view")
            if not isinstance(ws_name, str) or not ws_name.strip() or not isinstance(view_name, str) or not view_name.strip():
                warnings.append(f"页面 [{page.get('name', '')}] 组件 [{component}] 的视图绑定缺少 worksheet 或 view。")
                continue
            if component not in components:
                warnings.append(f"页面 [{page.get('name', '')}] 的绑定组件 [{component}] 不在 View 组件列表中。")
            ws = ws_by_name.get(ws_name)
            if not ws:
                warnings.append(f"页面 [{page.get('name', '')}] 组件 [{component}] 绑定的工作表 [{ws_name}] 不存在。")
                continue
            view_names = {v.rsplit("(", 1)[0].strip() for v in (ws.get("views") or [])
                          if isinstance(v, str) and v.endswith(")") and "(" in v}
            if view_name not in view_names:
                warnings.append(f"页面 [{page.get('name', '')}] 组件 [{component}] 绑定的视图 [{ws_name}/{view_name}] 不存在。")

    return {
        "passed": len(errors) == 0,
        "errorCount": len(errors),
        "warningCount": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }


def cmd_resolve_task(app_dir: str, task_id: str, evidence: str, outputs_json: str = "") -> Dict[str, Any]:
    """跨步骤返工后依据实际修复及核验证据归并回执；未实测时如实说明。"""
    app_dir = os.path.abspath(app_dir)
    run_data = require_run(app_dir)
    run_id = run_data["runId"]
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("resolve-task 必须提供非空的线上核验依据 --evidence。")

    extra_outputs: Dict[str, Any] = {}
    if outputs_json and outputs_json.strip():
        try:
            parsed = json.loads(outputs_json)
            if not isinstance(parsed, dict):
                raise ValueError("outputs-json 必须是 JSON 对象")
            extra_outputs = parsed
        except Exception as exc:
            raise ValueError(f"--outputs-json 不是合法的 JSON 对象：{exc}") from exc

    context = load_json(os.path.join(app_dir, "hap-context.json")) or {}
    current_stage = context.get("progress", "step1") or "step1"
    matched_def: Optional[Dict[str, Any]] = None
    for candidate_stage in (
        current_stage,
        "step1",
        "app_created",
        "step2a_done",
        "worksheets_created",
        "fields_refreshed",
        "config_completed",
    ):
        for t in get_stage_tasks_definitions(app_dir, candidate_stage):
            if t["taskId"] == task_id:
                matched_def = t
                break
        if matched_def is not None:
            break

    receipt_rel = matched_def["receiptPath"] if matched_def else os.path.join(".build", "receipts", f"{task_id}.json")
    receipt_path = os.path.join(app_dir, receipt_rel)
    previous = load_json(receipt_path)
    archived_path = ""
    if os.path.exists(receipt_path):
        archive_dir = os.path.join(app_dir, ".build", "archived-receipts")
        os.makedirs(archive_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        archived_path = os.path.join(archive_dir, f"{task_id}.reconciled-{ts}.bak")
        with open(receipt_path, "rb") as src_f, open(archived_path, "wb") as dst_f:
            dst_f.write(src_f.read())

    merged_outputs: Dict[str, Any] = {}
    if isinstance(previous, dict) and isinstance(previous.get("outputs"), dict):
        merged_outputs.update(previous["outputs"])
    merged_outputs.update(extra_outputs)

    target_meta = (
        matched_def["target"]
        if matched_def
        else (previous.get("target") if isinstance(previous, dict) and isinstance(previous.get("target"), dict) else {"type": "task", "name": task_id})
    )
    step_val = (
        matched_def["step"]
        if matched_def
        else (str(previous.get("step", "")) if isinstance(previous, dict) else "")
    )

    reconciled_receipt = {
        "taskId": task_id,
        "runId": run_id,
        "executor": {"kind": "reconciled", "agentId": "orchestrator-reconciled"},
        "step": step_val,
        "target": target_meta,
        "status": "succeeded",
        "outputs": merged_outputs,
        "verification": {
            "passed": True,
            "evidence": [evidence.strip()],
        },
        "issues": [],
    }
    grp_err = _group_receipt_missing_worksheets(reconciled_receipt, matched_def["target"] if matched_def else None)
    if grp_err:
        raise ValueError(grp_err)

    save_json(receipt_path, reconciled_receipt)

    record_file = os.path.join(app_dir, ".build", "dispatch-registry.json")
    registry = load_json(record_file) or {}
    registry[task_id] = {
        "taskId": task_id,
        "agentId": "orchestrator-reconciled",
        "runId": run_id,
        "status": "succeeded",
        "reason": "reconciled",
        "timestamp": datetime.datetime.now().isoformat(),
    }
    save_json(record_file, registry)

    return {
        "taskId": task_id,
        "resolved": True,
        "receiptPath": receipt_path,
        "archivedPreviousReceipt": archived_path,
    }


def _background_task_status(app_dir: str, run_id: str, registry: Dict[str, Any]) -> Dict[str, Any]:
    """只读追踪后台任务（Step 5）状态，供阶段 3/4 进度与交付汇总可见，不触发重复派发。"""
    receipt_path = os.path.join(app_dir, ".build", "receipts", "step5-sample-data.json")
    state, issue = task_state(receipt_path, "step5-sample-data", run_id, registry.get("step5-sample-data", {}))
    info: Dict[str, Any] = {"status": state}
    if issue:
        info["issue"] = issue
    return {"step5-sample-data": info}


def cmd_refresh(app_dir: str) -> Dict[str, Any]:
    app_dir = os.path.abspath(app_dir)
    context = load_json(os.path.join(app_dir, "hap-context.json")) or {}
    run_data = require_run(app_dir)
    run_id = run_data.get("runId", "")
    stage = context.get("progress", "step1")

    all_tasks = get_stage_tasks_definitions(app_dir, stage)
    registry = load_json(os.path.join(app_dir, ".build", "dispatch-registry.json")) or {}

    counts = {"succeeded": 0, "running": 0, "pending_capacity": 0, "failed": 0, "blocked": 0, "planned": 0, "waiting_dependency": 0}
    succeeded_ids = set()
    states_by_id: Dict[str, str] = {}
    for t in all_tasks:
        tid = t["taskId"]
        r_path = os.path.join(app_dir, t["receiptPath"])
        state, _ = task_state(r_path, tid, run_id, registry.get(tid, {}), t.get("target"))
        states_by_id[tid] = state
        if state == "succeeded":
            succeeded_ids.add(tid)

    for t in all_tasks:
        tid = t["taskId"]
        state = states_by_id[tid]
        dep_ids = [d for d in (t.get("dependsOnTaskIds") or []) if isinstance(d, str) and d]
        if state in ("planned", "failed", "pending_capacity") and any(d not in succeeded_ids for d in dep_ids):
            counts["waiting_dependency"] += 1
        else:
            counts[state if state in counts else "planned"] += 1

    blocking_ids = [t["taskId"] for t in all_tasks if not t.get("isBackground", False)]
    phase_complete = all(tid in succeeded_ids for tid in blocking_ids)

    result: Dict[str, Any] = {
        "stage": stage,
        "total": len(all_tasks),
        "succeeded": counts["succeeded"],
        "running": counts["running"],
        "pendingCapacity": counts["pending_capacity"],
        "waitingDependency": counts["waiting_dependency"],
        "failed": counts["failed"],
        "blocked": counts["blocked"],
        "ready": counts["planned"],
        "currentWaveComplete": phase_complete or (counts["running"] == 0 and counts["failed"] == 0 and counts["blocked"] == 0 and counts["planned"] == 0 and counts["waiting_dependency"] > 0),
        "phaseComplete": phase_complete,
    }
    if canonical_stage(stage) in ("fields_refreshed", "config_completed"):
        result["backgroundTasks"] = _background_task_status(app_dir, run_id, registry)
    return result


def workflow_publication_status(outputs: Dict[str, Any]) -> str:
    status = outputs.get("status")
    if isinstance(status, str) and status:
        return status
    # 兼容旧回执的显式布尔标记。processId 在按钮建壳时就有，不能证明发布。
    if isinstance(outputs.get("published"), bool):
        return "published" if outputs["published"] else "draft"
    return "unknown"


def rule_condition_matches_fields(condition, fields):
    if not isinstance(condition, dict):
        return False
    if condition.get("type") == "group":
        children = condition.get("children")
        return (isinstance(children, list) and bool(children)
                and all(rule_condition_matches_fields(child, fields) for child in children))
    fid = condition.get("fieldId") or condition.get("field")
    return (condition.get("type") == "condition" and isinstance(fid, str)
            and fid in fields and bool(condition.get("operator")))


def _resolve_field_property(field: Dict[str, Any], prop: str) -> Tuple[bool, Any]:
    """支持顶层键（如 required / defaultValue）及点路径嵌套键（如 config.userPermission / config.expression）。"""
    if not isinstance(field, dict) or not isinstance(prop, str) or not prop.strip():
        return False, None
    key = prop.strip()
    if key in field:
        return True, field[key]
    if "." not in key:
        return False, None
    cur: Any = field
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def _field_prop_value_matches(actual: Any, expected: Any) -> bool:
    if actual == expected:
        if isinstance(actual, bool) != isinstance(expected, bool):
            return False
        return True
    # 兼容 HAP DSL 中单元素列表包装的默认值结构（如 defaultValue: [{source: "relation", ...}]）
    if isinstance(actual, list) and isinstance(expected, dict) and expected:
        return any(
            isinstance(item, dict) and all(item.get(k) == v for k, v in expected.items())
            for item in actual
        )
    return False


def has_rule_evidence(app_dir: str, outputs: Dict[str, Any], intents=()) -> bool:
    ids = outputs.get("ruleIds")
    checks = outputs.get("ruleChecks")
    if not isinstance(ids, list) or not isinstance(checks, list) or not checks:
        return False
    sheet_id = outputs.get("worksheetId")
    if not isinstance(sheet_id, str) or not sheet_id or os.path.basename(sheet_id) != sheet_id:
        return False
    artifact = load_json(os.path.join(app_dir, ".build", "artifacts", f"worksheet-{sheet_id}.json")) or {}
    if not isinstance(artifact, dict) or artifact.get("worksheetId") != sheet_id:
        return False
    fields_by_id = {f["id"]: f for f in artifact.get("fields", []) if isinstance(f, dict) and f.get("id")}
    fields_by_ref: Dict[str, Dict[str, Any]] = dict(fields_by_id)
    for fld in fields_by_id.values():
        alias = fld.get("alias")
        if isinstance(alias, str) and alias.strip():
            fields_by_ref.setdefault(alias.strip(), fld)

    known_view_ids = {
        v["id"] for v in (outputs.get("views") or [])
        if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"].strip()
    }
    known_action_ids = {
        a["id"] for a in (outputs.get("actions") or [])
        if isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"].strip()
    }

    covered, verified_ids = set(), set()
    verified_field_checks = 0
    for check in checks:
        if not isinstance(check, dict) or not isinstance(check.get("intent"), str) or not check["intent"].strip():
            return False
        intent_text = check["intent"].strip()
        src_intent = check.get("sourceIntent")
        src_text = src_intent.strip() if isinstance(src_intent, str) and src_intent.strip() else ""

        raw_rule_id = check.get("ruleId")
        has_nonempty_rule_id = isinstance(raw_rule_id, str) and bool(raw_rule_id.strip())
        if "ruleId" in check and has_nonempty_rule_id:
            rule_id = raw_rule_id.strip()
            if not check.get("name") or check.get("enabled") is not True:
                return False
            if not rule_condition_matches_fields(check.get("conditions"), fields_by_ref):
                return False
            verified_ids.add(rule_id)
            covered.add(intent_text)
            if src_text:
                covered.add(src_text)
            continue

        # 显式视图/动作承接项：核对真实已创建 viewId / actionId，不误杀同表已验证的业务规则
        reason = check.get("reason") or check.get("basis")
        has_reason = isinstance(reason, str) and bool(reason.strip())
        if isinstance(check.get("viewId"), str) and check["viewId"].strip():
            if check["viewId"].strip() not in known_view_ids or not has_reason:
                return False
            covered.add(intent_text)
            if src_text:
                covered.add(src_text)
            continue
        if isinstance(check.get("actionId"), str) and check["actionId"].strip():
            if check["actionId"].strip() not in known_action_ids or not has_reason:
                return False
            covered.add(intent_text)
            if src_text:
                covered.add(src_text)
            continue

        raw_field_id, prop = check.get("fieldId"), check.get("property")
        field_ids_list = check.get("fieldIds")
        if isinstance(field_ids_list, list) and field_ids_list:
            fids = [str(x).strip() for x in field_ids_list if str(x).strip()]
        elif isinstance(raw_field_id, str) and raw_field_id.strip():
            fids = [x.strip() for x in raw_field_id.split(",") if x.strip()]
        else:
            fids = []

        if fids:
            if not isinstance(prop, str) or not prop.strip() or prop.strip() in {"name", "alias", "id"} or "value" not in check:
                return False
            if not has_reason:
                return False
            prop_str = prop.strip()
            # 视图/动作附加说明（虽附带字段/视图/动作 ID，但声明的是视图/动作配置）：只要引用真实 ID 即不否决整表
            if prop_str.startswith(("view.", "views.", "action.", "actions.", "customAction.")):
                valid_refs = set(fields_by_ref.keys()) | known_view_ids | known_action_ids
                if not all(fid in valid_refs for fid in fids):
                    return False
                if known_view_ids or known_action_ids:
                    covered.add(intent_text)
                    if src_text:
                        covered.add(src_text)
                continue
            # 复合多属性路径（如 "config.expression / config.storeData"）拆段检查，全部字段须存在且至少命中一段真实属性
            if "/" in prop_str:
                if not all(fid in fields_by_ref for fid in fids):
                    return False
                sub_props = [p.strip() for p in prop_str.split("/") if p.strip()]
                matched_any = False
                for fid in fids:
                    fld = fields_by_ref[fid]
                    for sp in sub_props:
                        found, _ = _resolve_field_property(fld, sp)
                        if found:
                            matched_any = True
                            break
                if matched_any:
                    covered.add(intent_text)
                    if src_text:
                        covered.add(src_text)
                continue
            # 单一字段属性核验：严格比对真实字段属性值（支持嵌套点路径与单元素 defaultValue 列表）
            for fid in fids:
                fld = fields_by_ref.get(fid)
                if not fld:
                    return False
                found, actual_val = _resolve_field_property(fld, prop_str)
                if not found or not _field_prop_value_matches(actual_val, check["value"]):
                    return False
            verified_field_checks += 1
            covered.add(intent_text)
            if src_text:
                covered.add(src_text)
            continue

        # 无 fieldId 且无非空 ruleId：仅允许带非空 reason 的视图/动作或超范围说明不触发整表一票否决
        if not has_reason:
            return False
        if (
            (isinstance(prop, str) and prop.strip().startswith(("view.", "views.", "action.", "actions.", "customAction.")))
            or check.get("viewConfigEvidence")
            or check.get("viewFilterEvidence")
        ) and (known_view_ids or known_action_ids):
            covered.add(intent_text)
            if src_text:
                covered.add(src_text)
        # 其余纯文字说明（如跨表超范围 basis）不否决已有规则，也不计入 covered 避免掩盖未落地意图

    if not (all(isinstance(i, str) for i in ids) and verified_ids == set(ids)):
        return False
    # 至少须有 1 条已验真的业务规则或 1 条已验真的字段属性核验，防止仅靠空话/视图说明蒙混零规则表
    if not verified_ids and verified_field_checks == 0:
        return False
    raw_valid_intents = [i.strip() for i in set(intents) if isinstance(i, str) and i.strip()]
    if not raw_valid_intents:
        return True
    # 归并 businessRules 与 businessRulesNotes 中的同义/子串重复表述，避免同一条意图被重复计数
    def _norm_intent(s: str) -> str:
        return re.sub(r"[\s「」『』“”\"'()（）：:，,。；;]", "", s)
    norm_pairs = [(i, _norm_intent(i)) for i in sorted(raw_valid_intents, key=len, reverse=True)]
    valid_intents: List[str] = []
    kept_norms: List[str] = []
    for orig, norm in norm_pairs:
        if norm and any(norm in existing for existing in kept_norms):
            continue
        valid_intents.append(orig)
        kept_norms.append(norm)
    # 支持子代理将复合意图拆分为多条精细规则或字段属性核验：逐字命中、子串包含，或已验真的规则/拆分检查项覆盖规划意图数
    covered_norms = [_norm_intent(c) for c in covered]
    all_matched = all(
        i in covered
        or any(i in c or c in i for c in covered)
        or any(_norm_intent(i) and (_norm_intent(i) in cn or cn in _norm_intent(i)) for cn in covered_norms if cn)
        for i in valid_intents
    )
    return (
        all_matched
        or (len(verified_ids) >= len(valid_intents))
        or (len(verified_ids) + verified_field_checks > len(valid_intents) and len(verified_ids) >= 1)
    )


def receipt_delivery_notes(app_dir: str, run_id: str) -> List[Dict[str, Any]]:
    """列出本次运行最新回执中需要核对的交付项，独立于阶段推进门禁。"""
    folder = os.path.join(app_dir, ".build", "receipts")
    notes = []
    if not os.path.isdir(folder):
        return notes
    context = load_json(os.path.join(app_dir, "hap-context.json")) or {}
    plan = load_json(os.path.join(app_dir, "hap-plan.json")) or {}
    rule_notes = current_rule_notes(app_dir, context, run_id)
    planned = {w.get("name"): w.get("businessRules") or w.get("businessRulesNotes") or []
               for w in plan.get("worksheets", []) if isinstance(w, dict)}
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith(".json"):
            continue
        try:
            data = load_json(os.path.join(folder, filename))
        except FileNotFoundError:
            continue  # 并行恢复期间，旧回执可能刚被 reset-task 归档。
        if not isinstance(data, dict) or data.get("runId") != run_id or data.get("taskId") != filename[:-5]:
            continue
        outputs = data.get("outputs")
        outputs = outputs if isinstance(outputs, dict) else {}
        step = str(data.get("step") or filename.split("-", 1)[0][4:])
        target_name = (
            (data.get("target") or {}).get("name")
            or outputs.get("worksheetName")
            or outputs.get("pageName")
            or ""
        )
        entry = {
            "taskId": data["taskId"],
            "step": step,
            "targetName": target_name,
            "issues": data.get("issues") or [],
        }
        if step == "3":
            name = outputs.get("worksheetName") or (data.get("target") or {}).get("name")
            if not has_rule_evidence(app_dir, outputs, planned.get(name, []) + rule_notes.get(name, [])):
                entry["ruleEvidenceMissing"] = True
        if step in ("10", "11"):
            status = workflow_publication_status(outputs)
            if status != "published":
                entry["publicationStatus"] = status
        if step == "11" and outputs.get("actionEnabled") is not True:
            entry["actionEnabled"] = False if outputs.get("actionEnabled") is False else "unknown"
        if step == "4b":
            if outputs.get("completed") is False:
                entry["chatbotConfigCompleted"] = False
            if outputs.get("notes"):
                entry["chatbotNotes"] = outputs["notes"]
        if step == "6":
            if outputs.get("completed") is not True:
                entry["pageCompleted"] = False if outputs.get("completed") is False else "unknown"
            if outputs.get("notes"):
                entry["pageNotes"] = outputs["notes"]
        if entry["issues"] or "ruleEvidenceMissing" in entry or "publicationStatus" in entry or "actionEnabled" in entry or "chatbotConfigCompleted" in entry or "chatbotNotes" in entry or "pageCompleted" in entry or "pageNotes" in entry:
            notes.append(entry)
    return notes


def cmd_finalize(app_dir: str, progress: Optional[str]) -> Dict[str, Any]:
    app_dir = os.path.abspath(app_dir)
    skill_root = get_skill_root()
    context = load_json(os.path.join(app_dir, "hap-context.json")) or {}
    run_data = require_run(app_dir)
    run_id = run_data.get("runId", "")
    registry = load_json(os.path.join(app_dir, ".build", "dispatch-registry.json")) or {}

    current_progress = progress or context.get("progress", "")
    stage = current_progress if current_progress else "step1"

    all_tasks = get_stage_tasks_definitions(app_dir, stage)
    total_expected = len(all_tasks)

    succeeded_tasks = []
    failed_tasks = []
    running_tasks = []
    pending_capacity_tasks = []
    planned_tasks = []
    errors = []

    for t in all_tasks:
        task_id = t["taskId"]
        r_path = os.path.join(app_dir, t["receiptPath"])
        state, issue = task_state(r_path, task_id, run_id, registry.get(task_id, {}), t.get("target"))
        if state == "succeeded":
            succeeded_tasks.append(task_id)
        elif state in {"failed", "blocked"}:
            failed_tasks.append(task_id)
            errors.append(f"任务 [{task_id}] {state}: {issue}")
        elif state == "running":
            running_tasks.append(task_id)
        elif state == "pending_capacity":
            pending_capacity_tasks.append(task_id)
        else:
            planned_tasks.append(task_id)

    blocking_tasks = [t["taskId"] for t in all_tasks if not t.get("isBackground", False)]

    can_advance = set(blocking_tasks).issubset(succeeded_tasks)

    next_progress = current_progress
    stage_outputs: Dict[str, Any] = {}

    if can_advance:
        if stage in ("step1", "initial"):
            r_data = load_json(os.path.join(app_dir, ".build", "receipts", "step1-app-init.json")) or {}
            outputs = r_data.get("outputs", {})
            next_progress = "app_created"
            stage_outputs.update({
                "appId": outputs.get("appId"),
                "sections": len(outputs.get("sectionIdByName", {})),
                "customPages": len(outputs.get("customPageIdByName", {})),
            })

        elif stage in ("app_created", "step2a"):
            plan_ws = (load_json(os.path.join(app_dir, "hap-plan.json")) or {}).get("worksheets") or []
            plan_ws_by_name = {w.get("name"): w for w in plan_ws if isinstance(w, dict) and w.get("name")}
            ws_id_by_name = dict(context.get("worksheetIdByName", {}))
            has_relation_todo = False
            for t in all_tasks:
                if t["step"] == "2a":
                    r_data = load_json(os.path.join(app_dir, t["receiptPath"])) or {}
                    outputs = r_data.get("outputs", {})
                    ws_name = outputs.get("worksheetName") or t["target"].get("name")
                    ws_id = outputs.get("worksheetId")
                    if ws_name and ws_id:
                        ws_id_by_name[ws_name] = ws_id
                    ws_def = plan_ws_by_name.get(ws_name, {})
                    merged_rdefs = _merge_relation_defaults(ws_def.get("relationDefaults"), outputs.get("relationDefaults"))
                    if _worksheet_needs_step2b(ws_def, outputs.get("relationLayout"), merged_rdefs):
                        has_relation_todo = True
            next_progress = "step2a_done" if has_relation_todo else "worksheets_created"
            stage_outputs["worksheetsCreated"] = len(ws_id_by_name)

        elif stage in ("step2a_done", "step2b"):
            next_progress = "worksheets_created"
            stage_outputs["relationsConfigured"] = True

        elif stage in ("worksheets_created", "phase2_single_table"):
            merge_ok, merge_err = merge_and_validate_worksheet_context(app_dir, verbose=False)
            if not merge_ok:
                can_advance = False
                errors.append(f"merge_worksheet_context.py 校验失败: {merge_err}")
            else:
                view_id_by_name = dict(context.get("viewIdByName", {}))
                action_id_by_name = dict(context.get("actionIdByName", {}))
                chatbot_id_by_name = dict(context.get("chatbotIdByName", {}))
                rule_evidence_by_sheet = []
                for t in all_tasks:
                    r_data = load_json(os.path.join(app_dir, t["receiptPath"])) or {}
                    outputs = r_data.get("outputs", {})
                    if t["step"] == "3":
                        intents = t["planSlice"]["businessRules"] + t["contextSlice"]["businessRulesNotes"]
                        rule_evidence_by_sheet.append(has_rule_evidence(app_dir, outputs, intents))
                    if isinstance(outputs.get("viewIdByName"), dict):
                        view_id_by_name.update(outputs["viewIdByName"])
                    if isinstance(outputs.get("actionIdByName"), dict):
                        action_id_by_name.update(outputs["actionIdByName"])
                    if isinstance(outputs.get("chatbotIdByName"), dict):
                        chatbot_id_by_name.update(outputs["chatbotIdByName"])
                    elif outputs.get("chatbotName") and outputs.get("chatbotId"):
                        chatbot_id_by_name[outputs["chatbotName"]] = outputs["chatbotId"]

                next_progress = "fields_refreshed"
                stage_outputs.update({
                    "fieldsRefreshed": True,
                    "viewsCreated": len(view_id_by_name),
                    "actionsCreated": len(action_id_by_name),
                    "chatbotsCreated": len(chatbot_id_by_name),
                    "businessRulesConfigured": all(rule_evidence_by_sheet),
                })

        elif stage in ("fields_refreshed", "phase3_configs", "page_shells_created", "phase3"):
            role_id_by_name = dict(context.get("roleIdByName", {}))
            wf_designed_count = 0
            for t in all_tasks:
                r_data = load_json(os.path.join(app_dir, t["receiptPath"])) or {}
                outputs = r_data.get("outputs", {})
                if isinstance(outputs.get("roleIdByName"), dict):
                    role_id_by_name.update(outputs["roleIdByName"])
                elif outputs.get("roleName") and outputs.get("roleId"):
                    role_id_by_name[outputs["roleName"]] = outputs["roleId"]
                if outputs.get("workflowDesign") or outputs.get("actionWorkflowDesign"):
                    wf_designed_count += 1

            next_progress = "config_completed"
            stage_outputs.update({
                "rolesCreated": len(role_id_by_name),
                "workflowsDesigned": wf_designed_count,
                "sampleDataDispatched": (
                    "step5-sample-data" in succeeded_tasks
                    or "step5-sample-data" in running_tasks
                    or bool(registry.get("step5-sample-data", {}).get("agentId"))
                ),
            })

        elif stage in ("config_completed", "phase4_deploy"):
            next_progress = "completed"
            stage_outputs["buildCompleted"] = True

    report_data = {
        "schemaVersion": "1.1",
        "runId": run_id,
        "phase": stage,
        "progressBefore": current_progress,
        "taskSummary": {
            "expected": total_expected,
            "succeeded": len(succeeded_tasks),
            "failed": len(failed_tasks),
            "running": len(running_tasks),
            "pendingCapacity": len(pending_capacity_tasks),
            "planned": len(planned_tasks),
            "retryPending": 0,
        },
        "execution": {
            "mode": "subagent_required",
            "subagentExecutionVerified": (all(tid in succeeded_tasks for tid in blocking_tasks) if total_expected > 0 else True),
            "inlineExecutionDetected": False,
        },
        "outputs": stage_outputs,
        "validation": {"passed": can_advance, "errors": errors, "warnings": []},
        "nextProgress": next_progress,
        "canAdvance": can_advance,
        "nextAction": "advance" if can_advance else "prepare",
        "runningTaskIds": running_tasks,
        "pendingCapacityTaskIds": pending_capacity_tasks,
        "plannedTaskIds": planned_tasks,
        "failedTaskIds": failed_tasks,
        "deliveryNotes": receipt_delivery_notes(app_dir, run_id),
    }
    if canonical_stage(stage) in ("fields_refreshed", "config_completed"):
        report_data["backgroundTasks"] = _background_task_status(app_dir, run_id, registry)
    if canonical_stage(stage) == "fields_refreshed" and set(failed_tasks).intersection(blocking_tasks):
        report_data["reviewLaterTasks"] = {
            "prepareProgress": "config_completed",
            "instruction": "准备下一阶段候选包，按各任务的真实字段、角色和入口依赖派发可独立完成项；当前阶段仍按原回执验收。",
        }
    save_json(os.path.join(app_dir, ".build", "phase-report.json"), report_data)
    return report_data


def cmd_advance(app_dir: str) -> Dict[str, Any]:
    app_dir = os.path.abspath(app_dir)
    run_data = require_run(app_dir)
    report = load_json(os.path.join(app_dir, ".build", "phase-report.json"))
    if report and report.get("runId") != run_data["runId"]:
        raise ValueError("阶段报告不属于当前运行，须重新核验本批次回执，不能直接推进。")
    if not report or not report.get("canAdvance"):
        return {
            "advanced": False,
            "nextAction": "prepare" if report else "finalize",
            "reason": "阶段尚未完成；继续核实回执、修复未完成任务并处理无依赖工作。",
        }

    context_path = os.path.join(app_dir, "hap-context.json")
    plan_path = os.path.join(app_dir, "hap-plan.json")
    context = load_json(context_path) or {}
    plan = load_json(plan_path) or {}

    stage = report.get("phase", "")
    next_progress = report.get("nextProgress", "")
    if canonical_stage(stage) != canonical_stage(context.get("progress", "")):
        return {
            "advanced": False,
            "nextAction": "finalize",
            "progress": context.get("progress", ""),
            "reason": "已保留其他阶段的任务回执；须按当前全局进度重新汇总，不能据此跳过未完成阶段。",
        }
    all_tasks = get_stage_tasks_definitions(app_dir, stage)

    # finalize 与 advance 之间可能有任务被重置或补回，按当前回执再次核实门禁。
    for task in all_tasks:
        if task.get("isBackground"):
            continue
        state, _ = task_state(os.path.join(app_dir, task["receiptPath"]), task["taskId"],
                              run_data["runId"], {}, task.get("target"))
        if state != "succeeded":
            return {"advanced": False, "nextAction": "finalize", "taskId": task["taskId"],
                    "reason": "阶段报告生成后阻塞任务已有变动，请重新汇总当前回执。"}

    if stage in ("step1", "initial"):
        r_data = load_json(os.path.join(app_dir, ".build", "receipts", "step1-app-init.json")) or {}
        outputs = r_data.get("outputs", {})
        context["appId"] = outputs.get("appId")
        if outputs.get("appUrl"):
            context["appUrl"] = outputs["appUrl"]
        context["sectionIdByName"] = outputs.get("sectionIdByName", {})
        context["customPageIdByName"] = outputs.get("customPageIdByName", {})
        if plan.get("language"):
            context["language"] = plan["language"]

    elif stage in ("app_created", "step2a"):
        ws_id_by_name = context.get("worksheetIdByName", {})
        rel_layout_by_ws = context.get("relationLayoutByWorksheet", {})
        rel_defaults_by_ws = context.get("relationDefaultsByWorksheet", {})
        plan_ws_by_name = {
            w.get("name"): w for w in (plan.get("worksheets") or []) if isinstance(w, dict) and w.get("name")
        }
        ws_fields_preview = context.get("worksheetFieldsPreview", {})
        rule_notes_by_sheet = {}
        field_options_ctx = list(context.get("fieldOptionsContext", []))
        existing_opt_ws = {item.get("name") for item in field_options_ctx if isinstance(item, dict)}

        for t in all_tasks:
            if t["step"] == "2a":
                r_data = load_json(os.path.join(app_dir, t["receiptPath"])) or {}
                outputs = r_data.get("outputs", {})
                ws_name = outputs.get("worksheetName") or t["target"].get("name")
                ws_id = outputs.get("worksheetId")
                if ws_name and outputs.get("businessRulesNotes"):
                    rule_notes_by_sheet[ws_name] = outputs["businessRulesNotes"]
                if ws_name and ws_id:
                    ws_id_by_name[ws_name] = ws_id
                if ws_name and isinstance(outputs.get("relationLayout"), list) and outputs["relationLayout"]:
                    rel_layout_by_ws[ws_name] = outputs["relationLayout"]
                ws_def = plan_ws_by_name.get(ws_name, {})
                merged_rdefs = _merge_relation_defaults(ws_def.get("relationDefaults"), outputs.get("relationDefaults"))
                if ws_name and merged_rdefs:
                    rel_defaults_by_ws[ws_name] = merged_rdefs
                if ws_name and isinstance(outputs.get("fields"), list):
                    ws_fields_preview[ws_name] = [
                        {"name": f.get("name"), "id": f.get("id"), "alias": f.get("alias"), "type": f.get("type")}
                        for f in outputs["fields"]
                        if isinstance(f, dict)
                    ]
                    opt_fields = [
                        {"name": f.get("name"), "alias": f.get("alias"), "options": f.get("options")}
                        for f in outputs["fields"]
                        if isinstance(f, dict) and f.get("options")
                    ]
                    if opt_fields and ws_name not in existing_opt_ws:
                        field_options_ctx.append({"name": ws_name, "fields": opt_fields})
                        existing_opt_ws.add(ws_name)
            elif t["step"] == "1b":
                if os.path.exists(os.path.join(app_dir, t["receiptPath"])):
                    context["appDescUpdated"] = True

        context["worksheetIdByName"] = ws_id_by_name
        context["businessRulesNotesByWorksheet"] = rule_notes_by_sheet
        context["relationLayoutByWorksheet"] = rel_layout_by_ws
        if rel_defaults_by_ws:
            context["relationDefaultsByWorksheet"] = rel_defaults_by_ws
        context["worksheetFieldsPreview"] = ws_fields_preview
        context["fieldOptionsContext"] = field_options_ctx

    elif stage in ("worksheets_created", "phase2_single_table"):
        view_id_by_name = context.get("viewIdByName", {})
        views_by_ws = context.get("viewsByWorksheet", {})
        action_id_by_name = context.get("actionIdByName", {})
        action_proc_by_key = context.get("actionProcessIdByKey", {})
        action_provenance = dict(context.get("actionProvenanceByKey", {}))
        chatbot_id_by_name = context.get("chatbotIdByName", {})

        for t in all_tasks:
            r_data = load_json(os.path.join(app_dir, t["receiptPath"])) or {}
            outputs = r_data.get("outputs", {})
            ws_name = outputs.get("worksheetName") or t["target"].get("name", "")
            if isinstance(outputs.get("viewIdByName"), dict):
                view_id_by_name.update(outputs["viewIdByName"])
            if ws_name and isinstance(outputs.get("views"), list):
                views_by_ws[ws_name] = outputs["views"]
                for v in outputs["views"]:
                    if isinstance(v, dict) and v.get("name") and v.get("id"):
                        view_id_by_name.setdefault(f"{ws_name}/{v['name']}", v["id"])
            if isinstance(outputs.get("actionIdByName"), dict):
                action_id_by_name.update(outputs["actionIdByName"])
            if isinstance(outputs.get("actionProcessIdByKey"), dict):
                action_proc_by_key.update({k: v for k, v in outputs["actionProcessIdByKey"].items() if v})
            if ws_name and isinstance(outputs.get("actions"), list):
                for act in outputs["actions"]:
                    if isinstance(act, dict) and act.get("name"):
                        a_name = act["name"]
                        if act.get("id"):
                            action_id_by_name.setdefault(f"{ws_name}/{a_name}", act["id"])
                        proc_id = act.get("processId") or act.get("workflowId")
                        if proc_id:
                            action_proc_by_key[f"{ws_name}::{a_name}"] = proc_id
                        if act.get("id") and isinstance(act.get("createdByBuild"), bool):
                            action_provenance[f"{ws_name}::{a_name}"] = {
                                k: act[k] for k in ("id", "createdByBuild", "disabledForWorkflowSetup", "initialEnabled") if k in act
                            }
            if isinstance(outputs.get("chatbotIdByName"), dict):
                chatbot_id_by_name.update(outputs["chatbotIdByName"])
            elif outputs.get("chatbotName") and outputs.get("chatbotId"):
                chatbot_id_by_name[outputs["chatbotName"]] = outputs["chatbotId"]
            if isinstance(outputs.get("chatbotContext"), list):
                for b in outputs["chatbotContext"]:
                    if isinstance(b, dict) and b.get("name") and b.get("id"):
                        chatbot_id_by_name[b["name"]] = b["id"]

        context["viewIdByName"] = view_id_by_name
        context["viewsByWorksheet"] = views_by_ws
        context["actionIdByName"] = action_id_by_name
        context["actionProcessIdByKey"] = action_proc_by_key
        context["actionProvenanceByKey"] = action_provenance
        context["chatbotIdByName"] = chatbot_id_by_name

    elif stage in ("fields_refreshed", "phase3_configs", "page_shells_created", "phase3"):
        role_id_by_name = context.get("roleIdByName", {})
        role_ctx = list(context.get("roleContext", []))
        seen_roles = {r.get("name") for r in role_ctx if isinstance(r, dict)}
        wf_designs = context.get("workflowDesigns", {})
        act_wf_designs = context.get("actionWorkflowDesigns", {})
        page_results = []

        for t in all_tasks:
            r_path = os.path.join(app_dir, t["receiptPath"])
            if not os.path.exists(r_path):
                continue
            r_data = load_json(r_path) or {}
            outputs = r_data.get("outputs", {})
            if isinstance(outputs.get("roleIdByName"), dict):
                role_id_by_name.update(outputs["roleIdByName"])
            if outputs.get("roleName") and outputs.get("roleId"):
                r_name = outputs["roleName"]
                r_id = outputs["roleId"]
                role_id_by_name[r_name] = r_id
                if r_name not in seen_roles:
                    role_ctx.append({"name": r_name, "id": r_id, "roleScope": outputs.get("roleScope", "general")})
                    seen_roles.add(r_name)
            if isinstance(outputs.get("workflowDesign"), dict):
                wd = outputs["workflowDesign"]
                if wd.get("name"):
                    wf_designs[wd["name"]] = wd
            if isinstance(outputs.get("actionWorkflowDesign"), dict):
                ad = outputs["actionWorkflowDesign"]
                ws_n = ad.get("worksheet") or ad.get("worksheetName", "")
                act_n = ad.get("name") or ad.get("actionName", "")
                if act_n:
                    act_wf_designs[f"{ws_n}::{act_n}"] = ad
            if t["step"] == "6":
                page_results.append({
                    "pageName": outputs.get("pageName") or t["target"].get("name"),
                    "completed": bool(outputs.get("completed", True)),
                    "notes": outputs.get("notes", []),
                })
            if t["step"] == "5" and r_data.get("status") == "succeeded":
                context["sampleDataCreated"] = True

        context["roleIdByName"] = role_id_by_name
        context["roleContext"] = role_ctx
        context["workflowDesigns"] = wf_designs
        context["actionWorkflowDesigns"] = act_wf_designs
        context["pageConfigurationResults"] = page_results

    elif stage in ("config_completed", "phase4_deploy"):
        workflows = plan.get("workflows", [])
        wf_map = {wf.get("name"): wf for wf in workflows if isinstance(wf, dict)}
        wf_results = []
        act_wf_results = []

        for t in all_tasks:
            r_data = load_json(os.path.join(app_dir, t["receiptPath"])) or {}
            outputs = r_data.get("outputs", {})
            if t["step"] == "10":
                wf_name = outputs.get("workflowName") or t["target"].get("name")
                proc_id = outputs.get("processId", "")
                st = workflow_publication_status(outputs)
                wf_results.append({
                    "name": wf_name,
                    "id": proc_id,
                    "status": st,
                    "description": outputs.get("description", ""),
                })
                if wf_name in wf_map and proc_id:
                    wf_map[wf_name]["processId"] = proc_id
                    if st in ("published", "draft"):
                        wf_map[wf_name]["published"] = (st == "published")
                    else:
                        wf_map[wf_name].pop("published", None)
            elif t["step"] == "11":
                ws_n = outputs.get("worksheetName", "")
                act_n = outputs.get("actionName", "")
                proc_id = outputs.get("processId") or t["target"].get("id", "")
                st = workflow_publication_status(outputs)
                action_result = {
                    "worksheet": ws_n,
                    "name": act_n,
                    "id": proc_id,
                    "status": st,
                    "description": outputs.get("description", ""),
                }
                if isinstance(outputs.get("actionEnabled"), bool):
                    action_result["actionEnabled"] = outputs["actionEnabled"]
                act_wf_results.append(action_result)

        # 终态顺带收口后台任务标记
        if is_task_succeeded(os.path.join(app_dir, ".build", "receipts", "step5-sample-data.json"),
                             "step5-sample-data", run_data["runId"]):
            context["sampleDataCreated"] = True
        if os.path.exists(os.path.join(app_dir, ".build", "receipts", "step1b-app-desc.json")):
            context["appDescUpdated"] = True

        plan["workflows"] = list(wf_map.values())
        context["workflowResults"] = wf_results
        context["customActionWorkflowResults"] = act_wf_results
        save_json(plan_path, plan)

    context["progress"] = next_progress
    context["buildRun"] = {
        "runId": report.get("runId", ""),
        "executionMode": "subagent_required",
        "lastPhaseReport": ".build/phase-report.json",
        "blocked": False,
    }
    save_json(context_path, context)

    return {
        "advanced": True,
        "stage": stage,
        "newProgress": next_progress,
        "contextPath": context_path,
    }


def main():
    parser = argparse.ArgumentParser(description="HAP App Copilot 报告驱动型薄运行时引擎")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_init = subparsers.add_parser("init", help="初始化 .build 运行目录与执行策略")
    p_init.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_init.add_argument("--skill-dir", type=str, default="", help="Skill 根目录")
    p_init.add_argument("--mcp-server", type=str, required=True, help="入口已选定的 MCP 服务名")

    p_prep = subparsers.add_parser("prepare", help="准备任务上下文与原始规则、计划入口")
    p_prep.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_prep.add_argument("--progress", type=str, default="", help="准备指定阶段候选任务，不改变全局进度；执行前核实实际依赖")
    p_prep.add_argument("--include-pending-capacity", action="store_true", default=True, help="兼容旧调用；默认已包含容量等待任务")

    p_disp = subparsers.add_parser("dispatched", help="记录已成功派发任务（支持单条或单次批量登记）")
    p_disp.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_disp.add_argument("--task-id", type=str, default="", help="单个任务 ID（与 --agent-id 配对）")
    p_disp.add_argument("--agent-id", type=str, default="", help="单个 Subagent 实例 ID")
    p_disp.add_argument("--items", nargs="+", default=None, help="批量登记：多个 taskId=agentId 对")
    p_disp.add_argument("--items-json", type=str, default="", help="批量登记：JSON 数组 [{\"taskId\":..., \"agentId\":...}] 或对象 {\"taskId\": \"agentId\"}")

    p_cap = subparsers.add_parser("capacity-wait", help="标记任务进入容量等待")
    p_cap.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_cap.add_argument("--task-id", type=str, required=True, help="任务 ID")

    p_df = subparsers.add_parser("dispatch-failed", help="记录任务派发失败")
    p_df.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_df.add_argument("--task-id", type=str, required=True, help="任务 ID")
    p_df.add_argument("--reason-code", type=str, default="SUBAGENT_TOOL_ERROR", help="失败原因码")

    p_rst = subparsers.add_parser("reset-task", help="归档异常回执并解除单任务阻塞以便重新派发")
    p_rst.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_rst.add_argument("--task-id", type=str, required=True, help="任务 ID")

    p_rsv = subparsers.add_parser("resolve-task", help="线上返工修复核实后将失败/阻塞任务正式归并为 succeeded 回执")
    p_rsv.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_rsv.add_argument("--task-id", type=str, required=True, help="任务 ID")
    p_rsv.add_argument("--evidence", type=str, required=True, help="线上核验通过的具体事实依据")
    p_rsv.add_argument("--outputs-json", type=str, default="", help="可选：补充或覆盖写入 outputs 的 JSON 对象字符串")

    p_val = subparsers.add_parser("validate-plan", help="构建前静态预检 hap-plan.json 结构闭环与自定义动作人工输入入口")
    p_val.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")

    p_ref = subparsers.add_parser("refresh", help="刷新任务状态与进度摘要")
    p_ref.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")

    p_fin = subparsers.add_parser("finalize", help="汇总校验回执并生成阶段报告")
    p_fin.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")
    p_fin.add_argument("--progress", type=str, default="", help="可选显式指定 progress")
    p_fin.add_argument("--advance-and-prepare", action="store_true", help="当 canAdvance 为 true 时，自动执行 advance 并准备下一阶段任务包")

    p_adv = subparsers.add_parser("advance", help="在报告放行后原子推进状态机")
    p_adv.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")

    p_stat = subparsers.add_parser("status", help="查看当前阶段状态")
    p_stat.add_argument("--app-dir", type=str, required=True, help="应用项目根目录")

    args = parser.parse_args()

    if args.command == "init":
        skill_dir = args.skill_dir if args.skill_dir else get_skill_root()
        res = cmd_init(args.app_dir, skill_dir, args.mcp_server)
    elif args.command == "prepare":
        res = cmd_prepare(args.app_dir, args.progress if args.progress else None, args.include_pending_capacity)
    elif args.command == "dispatched":
        batch_pairs = _parse_dispatch_items(args.items, args.items_json)
        if batch_pairs:
            if args.task_id or args.agent_id:
                if not (args.task_id and args.agent_id):
                    raise ValueError("使用 --task-id 与 --agent-id 时必须成对提供。")
                batch_pairs.insert(0, (args.task_id, args.agent_id))
            res = cmd_record_dispatches_batch(args.app_dir, batch_pairs, "running")
        else:
            if not args.task_id or not args.agent_id:
                raise ValueError("dispatched 必须提供 --task-id 与 --agent-id，或使用 --items / --items-json 批量登记。")
            res = cmd_record_dispatch(args.app_dir, args.task_id, args.agent_id, "running")
    elif args.command == "capacity-wait":
        res = cmd_record_dispatch(args.app_dir, args.task_id, "", "pending_capacity")
    elif args.command == "dispatch-failed":
        res = cmd_record_dispatch(args.app_dir, args.task_id, "", "failed", args.reason_code)
    elif args.command == "reset-task":
        res = cmd_reset_task(args.app_dir, args.task_id)
    elif args.command == "resolve-task":
        res = cmd_resolve_task(args.app_dir, args.task_id, args.evidence, args.outputs_json)
    elif args.command == "validate-plan":
        res = cmd_validate_plan(args.app_dir)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        sys.exit(0 if res["passed"] else 1)
    elif args.command == "refresh":
        res = cmd_refresh(args.app_dir)
    elif args.command == "finalize":
        res = cmd_finalize(args.app_dir, args.progress if args.progress else None)
        if args.advance_and_prepare:
            if res.get("canAdvance"):
                adv_res = cmd_advance(args.app_dir)
                res["advancedResult"] = adv_res
                next_prog = adv_res.get("newProgress") or res.get("nextProgress") or ""
                if adv_res.get("advanced") and next_prog and next_prog != "completed":
                    res["nextStagePrepare"] = cmd_prepare(args.app_dir, next_prog, True)
            elif (
                not res.get("failedTaskIds")
                and not res.get("runningTaskIds")
                and res.get("plannedTaskIds")
            ):
                next_wave = cmd_prepare(args.app_dir, res.get("phase") or None, True)
                if next_wave.get("readyTasks"):
                    res["nextWavePrepare"] = next_wave
    elif args.command == "advance":
        res = cmd_advance(args.app_dir)
    elif args.command == "status":
        res = cmd_refresh(args.app_dir)
    else:
        res = {"error": f"Unknown command: {args.command}"}

    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        sys.exit(2)
