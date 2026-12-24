# HTTP 工具接口

[← 返回 README](../../README.md) | [文档索引](../README.md) | [工具参考](./tools.md) | [独立部署](./standalone.md)

除了 MCP（`/app-mcp`），插件还提供一套 HTTP 工具接口，调用效果与 MCP 工具一致：共享同一套参数校验、模板令牌、队列并发限制和结果格式。

所有接口挂在 ComfyUI 的插件前缀 `/mcp-server/api` 下。

## 地址与开关

```text
http://<ComfyUI 主机>:<ComfyUI 端口>/mcp-server/api/tools/<tool>
```

- 总开关：管理弹窗 **设置 → 运行设置 → 启用 HTTP 工具接口**（`http_tools_enabled`，默认开启）。关闭后所有 `/tools/*` 返回 `404`。
- 可选鉴权：**HTTP 工具接口令牌**（`http_tools_token`，默认空）。非空时请求必须带：

  ```text
  Authorization: Bearer <token>
  ```

  也可用环境变量 `MCP_HTTP_TOOLS_TOKEN` / `MCP_HTTP_TOOLS_ENABLED` 覆盖。
- 配置存放在 `mcp_settings.json`（`MCP_SETTINGS_FILE` 可改路径）。

## 接口列表

| 接口 | 方法 | 对应 MCP 工具 |
| --- | --- | --- |
| `/tools/{tool}` | POST | 所有工具通用入口，JSON body 即工具参数 |
| `/tools/list_templates` | GET | `list_templates()` |
| `/tools/get_template?name=<模板名>` | GET | `get_template(name)` |
| `/tools/read_template_doc?name=<模板名>&title=<文档标题>` | GET | `read_template_doc(name, title)` |
| `/tools/get_template_result?name=<模板名>&run_id=<run_id>&wait=false&timeout=120` | GET | `get_template_result(...)` |
| `/tools/list_models?folder=loras&keywords=anima` | GET | `list_models(folder, keywords)` |
| `/tools/get_template_authoring_guide` | GET | `get_template_authoring_guide()`，返回 `text/markdown` |
| `/tools/run_template` | POST | `run_template(...)` |
| `/tools/run_templates` | POST | `run_templates(...)` |
| `/tools/update_template_doc` | POST | `update_template_doc(...)` |
| `/tools/upload_image` | POST | `upload_image(source)` |

读接口也可以用 POST 调用 `/tools/{tool}`；写操作只接受 POST（用 GET 调用会返回 `405`）。

## 请求参数

POST 请求体为 JSON 对象，字段与 MCP 工具参数一致：

| 工具 | 参数 |
| --- | --- |
| `list_templates` | 无 |
| `get_template` | `{"name": "模板名"}` |
| `read_template_doc` | `{"name": "模板名", "title": "文档章节"}` |
| `update_template_doc` | `{"name": "...", "title": "...", "content": "...", "mode": "replace"}`（`mode` 可选 `replace` / `append`，默认 `replace`） |
| `get_template_authoring_guide` | 无 |
| `upload_image` | `{"source": "本地路径 / URL / data URL"}` |
| `list_models` | `{"folder": "loras", "keywords": "anima"}`（均可选） |
| `run_template` | `{"name": "...", "params": {...}, "wait": true, "template_token": "..."}`（`params` 可以是 JSON 对象或 JSON 字符串） |
| `run_templates` | `{"pipeline": {...}, "timeout_per_step": 300}`（`pipeline` 可以是对象或 JSON 字符串） |
| `get_template_result` | `{"name": "...", "run_id": "...", "wait": false, "timeout": 120}` |

GET 调用使用同名查询参数；未知参数、缺失必填参数或类型错误返回 `400` 并说明原因。

## 响应约定

成功时直接返回与 MCP 工具相同的 JSON 结构，不额外包一层 `data`：

```json
{
  "name": "txt2img.app",
  "title": "文生图",
  "inputs": {
    "prompt": { "type": "string", "default": "a cat" }
  },
  "outputs": {
    "image": { "type": "image" }
  },
  "docs": ["usage"],
  "template_token_required": false
}
```

`get_template_authoring_guide` 成功时返回 `Content-Type: text/markdown` 的纯文本指南。

失败时返回 `{"error": "..."}`（可能附带 `tip`、`recovery`、`error_code` 等字段，与 MCP 返回一致），HTTP 状态码如下：

| 状态码 | 含义 |
| --- | --- |
| `200` | 成功；`run_template` 返回 `completed` / `queued` / `timeout`（带 `run_id`）都算成功 |
| `400` | JSON 非法、缺少参数、参数类型错误、模板参数校验失败 |
| `401` | 已配置 HTTP 工具令牌但请求未携带或携带错误 |
| `403` | 模板已禁用、功能开关关闭（如 `update_template_doc`、编写指南工具）、模板令牌无效/过期/超限 |
| `404` | 未知工具、模板不存在、文档章节不存在；或 HTTP 工具接口总开关已关闭 |
| `405` | 用 GET 调用了只支持 POST 的工具 |
| `429` | ComfyUI 队列达到 `max_concurrency` 限制 |
| `500` | 插件内部异常 |
| `502` | ComfyUI 拒绝提交或执行失败；响应中的 `error` 为可读摘要，`comfyui_error` 保留 ComfyUI 原始错误（节点错误列表 / `messages` / 异常类型与堆栈） |

`run_template` 超时返回 `200` + `status: "timeout"` + `run_id`，之后用 `/tools/get_template_result` 继续查询，与 MCP 流程一致。

## 示例

列出模板：

```bash
curl http://127.0.0.1:8188/mcp-server/api/tools/list_templates
```

读取模板：

```bash
curl "http://127.0.0.1:8188/mcp-server/api/tools/get_template?name=txt2img.app"
```

执行模板（同步等待）：

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/run_template \
  -H "Content-Type: application/json" \
  -d '{"name":"txt2img.app","params":{"prompt":"a cat"},"wait":true}'
```

带令牌执行：

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/run_template \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <http_tools_token>" \
  -d '{"name":"txt2img.app","params":{"prompt":"a cat"},"wait":false}'
# 返回 {"status":"queued","run_id":"..."} 后可用 get_template_result 轮询
```

批量 / 流水线：

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/run_templates \
  -H "Content-Type: application/json" \
  -d '{"pipeline":{"steps":[
        {"id":"cat","template":"txt2img.app","params":{"prompt":"a cat"}},
        {"id":"dog","template":"txt2img.app","params":{"prompt":"a dog"}}
      ]}}'
```

查询模型：

```bash
curl "http://127.0.0.1:8188/mcp-server/api/tools/list_models?folder=loras&keywords=anima"
```

更新模板文档（需开启「启用更新模板文档」）：

```bash
curl -X POST http://127.0.0.1:8188/mcp-server/api/tools/update_template_doc \
  -H "Content-Type: application/json" \
  -d '{"name":"txt2img.app","title":"usage","content":"## 用法\n传入 prompt。","mode":"replace"}'
```

## 说明

- 与 MCP 工具共用 `tool_service.py`，两边的校验、错误分类、结果裁剪保持一致。
- 模板令牌保护同样生效：`get_template` 返回的 `template_token_required` / `template_token` 需要在 `run_template` / `run_templates` 的每个 step 中回传。
- 新的 HTTP 工具接口与前端管理接口（`/templates`、`/settings`、`/workflows` 等）互不影响；旧的 `/templates/{name}/execute` 与 `/templates/{name}/result/{prompt_id}` 保留兼容。
- `upload_image` 可读取服务器本机文件并上传，`list_models` 和编写指南会返回本机路径。ComfyUI 使用 `--listen` 对外监听时，建议在设置中配置 `http_tools_token`。
