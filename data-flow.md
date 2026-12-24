# ComfyUI MCP Server 数据流程

## 一、模板创建（浏览器端绑定 + 后端校验保存）

```
用户点击顶部工具栏插件图标 -> 弹窗「模板」-> + 从工作流新建
        │
        ▼
┌──────────────────────── 前端 (js/ui/TemplateList.js) ────────────────────────┐
│ GET  /mcp-server/api/workflows          列出 ComfyUI 已保存的工作流            │
│ GET  /mcp-server/api/workflows/{name}   读取选中工作流 JSON                    │
│                                                                              │
│ extractWorkflowDefaults(workflow)                                            │
│   └─ 读取 MarkdownNote：title -> 标题，description -> 描述，其他 -> docs      │
│                                                                              │
│ generateApiPrompt(workflow)                                                  │
│   1. app.graph.serialize()  保存当前画布                                     │
│   2. app.graph.configure(workflow)                                           │
│   3. app.graphToPrompt()    由 ComfyUI 前端转换成 API 格式 prompt              │
│   4. 恢复画布，得到 api_prompt                                                │
│                                                                              │
│ POST /mcp-server/api/templates/inspect { api_prompt }                        │
└──────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────── 后端 (routes.py + template_manager.py) ──────────────┐
│ inspect_template_bindings                                                    │
│   └─ build_binding_catalog(api_prompt, object_info)                          │
│        ├─ 遍历 api_prompt 节点（子图 key 形如 "150:124"，已是扁平化结果）     │
│        ├─ 用 /object_info 判断每个控件类型、默认值、min/max/options          │
│        ├─ 跳过 [api_key, slot] 形式的连接值                                  │
│        └─ 输出节点目录：nodes[{api_key, class_type, title, widgets, outputs}] │
└──────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────── 前端 (js/ui/TemplateEditor.js) ──────────────────────┐
│ 用户在绑定编辑器里：                                                          │
│   ├─ 基本信息：模板名、标题、描述                                             │
│   ├─ 输入绑定：勾选 (api_key, widget)，设置对外名称、默认值                    │
│   │    └─ 类型自动推断为 string/number/boolean/object/array，保留 widget_type │
│   │    └─ 控件/名称为 seed 时标记 auto_random                                 │
│   ├─ 输出绑定：勾选输出节点并命名                                             │
│   └─ 模板文档：多份 Markdown（docs）                                          │
│                                                                              │
│ POST /mcp-server/api/templates（新建）或 PUT /templates/{name}（更新）        │
│   { name, title, description, docs, inputs, outputs, api_prompt, workflow }  │
└──────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
┌──────────────────────── 后端 (template_manager.save_template) ───────────────┐
│ _normalize_inputs / _normalize_outputs / _normalize_docs                     │
│ _apply_input_defaults(api_prompt, inputs)  把输入默认值同步进 api_prompt     │
│ 写出 templates/<safe_name>.json                                              │
│   { schema_version: 2, name, title, description, disabled, docs,             │
│     api_prompt, inputs, outputs, workflow? }                                 │
└──────────────────────────────────────────────────────────────────────────────┘
```

说明：

- 绑定坐标只有 `(api_key, widget)`；`workflow` 只作为不透明原始数据保存（用于图片元数据），不参与解析，也不会被写回 ComfyUI 用户工作流文件。
- 模板 JSON 每次请求都从磁盘读取，修改文件不需要重启。

## 二、工作流变更后重新生成 API Prompt

```
模板列表「重新生成 API Prompt」或编辑器「从工作流重新加载」
        │
        ├─ 再次 GET /workflows/{name} -> generateApiPrompt(workflow)
        ├─ POST /templates/inspect
        ├─ 前端按 (api_key, widget) / api_key 重新匹配已有绑定
        │    └─ 匹配不上的标记 invalid（不静默丢弃）
        └─ PUT /templates/{name} 保存新的 api_prompt 与绑定
```

## 三、模板执行（MCP）

```
AI 客户端 -> MCP 工具 (server.py)
        │
        ├─ list_templates()   -> template_manager.list_public_templates()
        ├─ get_template(name) -> build_public_template_schema(template) + 令牌字段
        ├─ read_template_doc(name, title) -> template["docs"][title]
        ├─ update_template_doc(...)       -> template["docs"]，需设置开关
        └─ run_template / run_templates
                │
                ▼
        execute_template(name, params)
          ├─ 读取 templates/<name>.json，检查 disabled / 模板令牌
          ├─ auto_random 输入生成随机数（seed 或 auto_random=true）
          ├─ 解析 @{...} 内联引用
          ├─ _validate_and_coerce_params：按 widget_type/type 校验并强制转换
          ├─ _inject_widget_values(api_prompt, inputs, params)
          │     └─ api_prompt[api_key]["inputs"][widget] = value
          ├─ 检查队列并发限制 -> POST ComfyUI /prompt
          └─ 等待 /history -> _extract_outputs 按 outputs[].api_key 提取节点输出
                └─ 返回公共结果 + @{result://...} / @{step://...} 引用
```

## 四、HTTP 工具接口（与 MCP 等效）

```
HTTP 客户端
   POST /mcp-server/api/tools/{tool}        所有工具（body 为 JSON 参数对象）
   GET  /mcp-server/api/tools/{read_tool}   只读工具别名（query 参数）
        │
        ▼
routes.py _handle_http_tool
   ├─ 检查 http_tools_enabled    关闭 -> 404
   ├─ 检查 http_tools_token      非空时要求 Authorization: Bearer（不匹配 -> 401）
   ├─ GET 仅允许 tool_service.READ_ONLY_TOOLS（否则 405）
   ├─ 解析 JSON body / query -> arguments
   └─ tool_service.call_tool(tool, arguments)
          ├─ 校验工具名、未知/缺失参数、参数类型（失败 -> 400）
          └─ 调用对应工具实现（与 server.py MCP 工具共用同一函数）
               ├─ 正常：payload + 200
               ├─ 超时：public result status=timeout + run_id，仍为 200
               └─ 错误：{"error": ...} + 400/403/404/429/500/502
        │
        ▼
ToolResult -> JSON 响应（编写指南返回 text/markdown）
```

MCP 与 HTTP 的关系：`server.py` 的每个 `@mcp.tool()` 只是把参数转给 `tool_service` 再序列化结果；HTTP 路由则把 `ToolResult` 按原状态码返回，两边行为一致。

## 五、设置读写

```
弹窗「设置」页
   ├─ GET  /mcp-server/api/settings          -> config.get_runtime_settings()
   └─ POST /mcp-server/api/settings {values} -> config.set_*() -> persist_runtime_settings()
                                                     └─ 写入 mcp_settings.json
模板编写指南开关 template_authoring_guide_enabled
   └─ 关闭时 server.py 的 list_tools handler 动态过滤 get_template_authoring_guide
```

## 六、启动迁移（migration.py）

```
插件 comfy_entrypoint() / standalone.main()
        │
        └─ migration.run_startup_migration()
             ├─ migrate_templates()
             │    └─ 扫描 templates/*.json
             │         仅处理 schema_version < 2：
             │           ├─ 输入/输出类型 -> 5 种基础类型，保留 widget_type
             │           ├─ seed 输入 -> auto_random: true
             │           ├─ MarkdownNote -> docs（排除 title/description）
             │           ├─ 默认值同步进 api_prompt
             │           └─ 写回 schema_version: 2
             └─ import_legacy_settings()
                  └─ 仅当 mcp_settings.json 不存在/为空时：
                       ├─ 读取 ComfyUI user/default/comfy.settings.json 的 MCPServer.*
                       ├─ 映射到 run_template_timeout / 令牌 / 并发 / 开关等
                       ├─ 应用后持久化 mcp_settings.json
                       └─ 不删除、不改写 ComfyUI 原始设置文件
```

迁移是幂等的：已迁移模板和已存在的 `mcp_settings.json` 不会被再次改写；异常只记日志，不阻塞启动。
