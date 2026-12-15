# 短工作文件与修补

下列材料为合成格式演示，不含正式案例答案。每个工作文件是独立 UTF-8 JSON 对象。只需要当前阶段的字段。每个 `--part` 只传一次，可按依赖顺序重复指定不同文件。重复对象 ID 会报错，同篇 `paper_cards` 按 `paper_id` 追加章节、比较条目和局限。由工具补齐空槽、原文归一化、可推导偏移、契约哈希和运行记录。

## 证据阶段

单源可省略 `source_id` 和卡片 `source_ids`。多源显式给出解析产物中的 ID。锚点和事实可省略自身 ID 由脚本生成，需在同批互引时推荐自取短 ID。所有内部 ID 用字母开头，后续可用字母、数字、点、下划线、冒号或连字符。

```json
{
  "paper_cards": [{
    "paper_id":"p1", "title":"Synthetic measurement study",
    "document_type":{"primary":"IMRAD_EXPERIMENT","confidence":0.8,"signals":["Results"],"fallback_used":false},
    "native_sections":[{"section_id":"s1","heading_original":"2 Results","argument_roles":["RESULT"],"anchor_ids":["a1"]}]
  }],
  "anchors":[{"anchor_id":"a1","physical_page":2,"excerpt":"At 20 C the median shift was -2.4 units."}],
  "fact_ledger":[{
    "fact_id":"f1","paper_id":"p1","canonical_key":"shift|median|20C",
    "subject":"sample","predicate":"median shift","object":{"lexical":"-2.4","unit":"units"},
    "qualifiers":[{"type":"PARAMETER","text":"20 C","anchor_ids":["a1"]}],
    "anchor_ids":["a1"],"evidence_status":"SUPPORTED"
  }]
}
```

补齐原文实际存在的书目信息和章节。子节给 `parent_id`，脚本按已出现父节生成路径。表格另加 `table_ref` 的 `table_id`、`row_keys`、`column_keys`、`continuation_of`。行列与页内摘录都要核实。`char_start` 含起点、`char_end` 不含终点，均相对源包中的物理页原文。

## 笔记阶段

```json
{
  "paper_cards":[{"paper_id":"p1","comparison":{
    "core_findings":[{"text":"在 20 C 条件下，中位偏移为 −2.4 单位（第 2 页）。","knowledge_item_ids":["k1"]}]
  }}],
  "knowledge_items":[{
    "item_id":"k1","paper_id":"p1","section_ids":["s1"],
    "statement_zh":"在 20 C 条件下，中位偏移为 −2.4 单位（第 2 页）。",
    "topic_tags":["偏移"],"method_tags":["中位数"],"argument_roles":["RESULT"],
    "evidence_type":"DIRECT_EXPERIMENT","fact_ids":["f1"],"anchor_ids":["a1"],
    "qualifiers":[{"type":"PARAMETER","text":"20 C","anchor_ids":["a1"]}],"evidence_status":"SUPPORTED"
  }],
  "field_maps":[{"source_path":"/knowledge_items","target_path":"/notes"}],
  "extensions":{"output":{"summary":"在 20 C 条件下，中位偏移为 −2.4 单位（第 2 页）。"}}
}
```

上例仅演示契约要求 `notes` 为条目数组、`summary` 为文本时的写法。根据实际契约替换。与 Canonical 同名同结构的字段自动复制；不同名用 JSON Pointer 映射，例如 `/uncertainties` 到 `/uncertainty`（两者均为数组时）。`extensions.output` 按契约同名顶层字段投影，适用于任务自定义内容；内部 ID 与原文出处须自行复查。不要同时指定父子目标，禁止映射覆盖 `case_id`。

比较维度为 `research_question`、`objects_inputs`、`methods_conditions`、`core_contributions`、`core_findings`、`limitations_negative_results`、`reproducibility_availability`。示例仅展示一维，实际按原文填充。卡片局限需要 `limitation_id`、`text`、`origin`、`knowledge_item_ids`、`anchor_ids`。

材料不足时指定 `--status partial` 或 `--status failed`。在片段的 `uncertainties` 数组中写入 `uncertainty_id`、`scope`、`code`、`message`、`severity`、`affected_ids`。若正文不可读，可仅交付已知来源、诊断和契约要求的空数组、允许的 null 或情况说明。不要编造占位结论。

## 修补阶段

`--patch` 接收数组。仅对已有锚点、Fact、KnowledgeItem 指定变化的字段；新增对象或卡片调整修改对应短片段后重建。修改摘录或页码会清理旧偏移并重新定位。先回看原文，以下只展示语法。

```json
[
  {"target_id":"a1","set":{"physical_page":2},"reason":"核对物理页与印刷页的差异"},
  {"target_id":"k1","set":{"fact_ids":["f1"]},"reason":"对齐已核验的事实 ID"}
]
```

初次构建失败时，保留全部原参数并追加补丁即可，失败文件不会替换上一版。已有记录可用 `--base` 和 `--patch` 生成新版本。修补取证后重查依赖该证据的表述。

## 语义复核

每包默认最多 12 条，`--limit` 可调。每个 `expected_claim_ids` 恰好回一条，仅引用该条 `allowed_evidence_ids`。记录变更后重新建包。`remaining` 表示本包以外的候选数量。

```json
{
  "schema_version":"review_batch.v1","status":"ok",
  "assessments":[{
    "claim_id":"k1","evidence_status":"SUPPORTED","qualifier_verdict":"RETAINED",
    "evidence_ids":["f1","a1"],"coverage_note":"对照原句，保留温度、方向与单位。",
    "scope_checks":{"subject_ok":true,"condition_ok":true,"sample_or_domain_ok":true,"metric_or_unit_ok":true,"polarity_ok":true},
    "suggested_action":null
  }]
}
```

各维判断按证据填写。`REPLACE_SPAN` 必须提供完整替换句 `replacement_text` 和修补后判断。证据不足用 `DISCLOSE_UNCERTAINTY`，写明原因。`RECLASSIFY` 仅用于知识条目。改锚点走结构补丁。复核后重新检查自定义摘要与条目一致性。
