# 工具参考

[← 返回 README](../../README.md) | [文档索引](../README.md) | [独立部署](./standalone.md) | [故障排查](./troubleshooting.md) | [HTTP 工具接口](./http.md)

本文描述 MCP 工具的参数、返回结构和推荐调用方式。

## 推荐调用流程

1. 调用 `list_templates()` 查看可用模板。
2. 调用 `get_template(name)` 读取输入参数、输出和文档入口。
3. 如 `description` 提到更多说明，再调用 `read_template_doc(name, title)`。
4. 调用 `run_template()` 执行单个任务，或用 `run_templates()` 一次运行多个独立任务或关联步骤。
5. 如果返回超时，用 `get_template_result()` 继续查询。

## 工具速览

| 工具 | 作用 |
| --- | --- |
| `list_templates()` | 列出可用模板，只返回名称和标题 |
| `get_template(name)` | 获取模板输入、输出、描述和可读取文档标题 |
| `read_template_doc(name, title)` | 读取模板文档中的指定章节 |
| `update_template_doc(name, title, content, mode)` | 替换或追加模板文档章节（需在设置中开启） |
| `get_template_authoring_guide()` | 返回纯文本模板编写指南（schema、创建/修改步骤与实际路径），受设置开关控制 |
| `run_template(name, params, wait)` | 执行单个模板 |
| `run_templates(pipeline, timeout_per_step)` | 一次顺序运行多个任务，用内联引用串联 |
| `upload_image(source)` | 上传用户提供的新图片 |
| `list_models(folder, keywords)` | 查询模型目录或模型文件 |
| `get_template_result(name, run_id, wait, timeout)` | 查询或继续等待执行结果 |

## `list_templates()`

列出所有可用模板。已禁用模板不会返回。

返回内容保持轻量，只包含 AI 需要选择模板所需的信息：

```json
[
  {
    "name": "txt2img.app",
    "title": "文生图"
  }
]
```

## `get_template(name)`

读取模板详情。常用于执行前确认参数。

返回字段：

- `name`：模板名称
- `title`：模板标题（新建模板时可由工作流的 `title` Markdown Note 预填，之后存在模板 JSON 中）
- `description`：模板说明（新建模板时可由 `description` Markdown Note 预填）
- `inputs`：AI 可填写的公共参数，只包含基础类型（`string`/`number`/`boolean`/`object`/`array`）、默认值和可用约束
- `outputs`：稳定的业务输出名称和类型，不暴露 ComfyUI 节点 ID
- `docs`：可通过 `read_template_doc()` 读取的模板文档标题列表
- `template_token_required`：当前是否要求执行令牌
- `template_token`：启用令牌保护时签发的执行令牌
- `template_token_expires_at`、`template_token_max_uses`：令牌失效时间和最大使用次数

说明：

- `node_id`、`api_key`、`widget` 等内部执行字段不会返回给 AI。
- 名为 `seed` 的输入会由运行时自动填入随机值，不需要 AI 传参。
- 已禁用模板不可查询。

## `read_template_doc(name, title)`

读取模板文档中的指定章节。

参数：

- `name`：模板名称
- `title`：文档标题，例如 `usage`、`examples`、`tips`

详细提示词规则、示例和注意事项可以放在模板的 **模板文档**（`docs`）中：在管理弹窗的模板编辑器「模板文档」页维护，或让 AI 调用 `update_template_doc()`（需开启「启用更新模板文档」），然后通过 `description` 提醒 AI 在需要时读取。

## `run_template(name, params, wait=true, template_token=null)`

执行单个模板。

参数：

- `name`：模板名称
- `params`：JSON 字符串，填写模板输入参数，例如 `'{"prompt": "a cat"}'`。任意字符串值都可用 `@{<ref>}` 内联嵌入引用（见 [内联引用](#内联引用-ref)）。
- `wait`：是否等待执行完成，默认 `true`
- `template_token`：启用令牌保护时必填，使用 `get_template()` 返回的同名字段

令牌达到最大成功入队次数或有效时间中的任一限制后失效。失效时重新调用 `get_template()` 获取当前模板信息和新令牌；参数错误、队列已满或提交失败不会消耗次数。

该令牌用于避免 Agent 在上下文压缩后复用旧模板信息，不是身份认证或访问控制机制。

`wait=true` 时，默认等待超时由管理弹窗的 **设置 → 运行设置 → 模板运行超时** 控制，默认 `120` 秒。

### 完成结果

```json
{
  "status": "completed",
  "outputs": {
    "最终提示词": {
      "type": "text",
      "value": "a cute cat, masterpiece",
      "ref": "result://abc-123/%E6%9C%80%E7%BB%88%E6%8F%90%E7%A4%BA%E8%AF%8D/0"
    },
    "输出图片": {
      "type": "image",
      "url": "http://127.0.0.1:8188/view?filename=output.png&type=output",
      "ref": "result://abc-123/%E8%BE%93%E5%87%BA%E5%9B%BE%E7%89%87/0",
      "markdown": "![输出图片](http://127.0.0.1:8188/view?filename=output.png&type=output)"
    }
  }
}
```

说明：

- 文本输出包含 `type`、`value`、`ref`。
- 图片、音频、GIF 等媒体输出包含 `type`、`url`、`ref`、`markdown`。
- `markdown` 只在需要展示媒体资源时返回，纯文本输出不会带该字段。
- `ref` 是不透明引用，可在下一次调用的 `params` 中以 `@{<ref>}` 内联嵌入。

### 超时结果

```json
{
  "status": "timeout",
  "run_id": "abc-123",
  "template": "txt2img.app",
  "outputs": {},
  "error": "Timed out after 120s",
  "continue_hint": "Use get_template_result(name, run_id, wait=true) to continue waiting for the same prompt."
}
```

超时不代表任务失败。继续调用 `get_template_result(name, run_id, wait=true)` 即可等待同一次运行。

执行失败时返回 `status: "failed"`、可读的 `error` 摘要（含出错节点 id/类型、异常类型和消息），并在 `comfyui_error` 中保留 ComfyUI 原始错误：执行失败时为 `messages`（含 `execution_error` 的 `exception_message`、`traceback`、节点输入输出），提交被拒时为 `error` 与 `node_errors` 原始结构；`details` 同步保留原始消息或响应体。

## 内联引用 (`@{ref}`)

`params` 里的任意字符串值都可用 `@{<ref>}` 内联嵌入引用，其中 `<ref>` 是上游输出 `ref` 字段里返回的完整字符串：`run_template` 用 `result://...`，`run_templates` 内部用 `step://...`。

图片输入还可以直接引用本地路径、`file://` URI、HTTP(S) URL 或 Base64 data URL，例如
`{"image": "@{/tmp/input.png}"}`。服务会自动上传并替换成 ComfyUI 文件名。

- **文字输出**会原样替换，可自由拼接：`{"prompt": "说明: @{result://abc-123/描述/0}. 风格: 动漫"}`
- **图片/GIF 输出**解析为上传后的文件名，应作为图片输入的整值：`{"image": "@{result://abc-123/输出图片/0}"}`

模板生成的图片就这样在调用之间传递——不要用 `upload_image()` 先下载再上传。

单步串联示例：

```python
result1 = run_template("txt2img.app", '{"prompt": "a cute cat"}')

result2 = run_template(
    "upscale.app",
    '{"image": "@{result://abc-123/%E8%BE%93%E5%87%BA%E5%9B%BE%E7%89%87/0}"}'
)
```

`upload_image()` 仅保留给需要独立上传结果的调用或旧客户端兼容；模板参数不需要先调用它，
直接传入图片 ref 即可。模板生成的图片更不能下载后再次上传。

## `run_templates(pipeline, timeout_per_step=300)`

一次调用中按顺序执行多个任务，并返回每一步的完整结果。它既适合批量调用（同一个模板使用不同参数运行多次），也适合有依赖的流水线。独立步骤不需要 ref；只有后续任务依赖前序输出时，才把前序输出的 `ref` 用 `@{step://...}` 内联嵌入。

多个独立任务示例：

```json
{
  "steps": [
    {
      "id": "cat",
      "template": "txt2img",
      "template_token": "<get_template 返回的令牌>",
      "params": {"prompt": "a cat"}
    },
    {
      "id": "dog",
      "template": "txt2img",
      "template_token": "<get_template 返回的令牌>",
      "params": {"prompt": "a dog"}
    }
  ]
}
```

只有任务需要前序输出时，才内联引用它：

```json
{
  "steps": [
    {
      "id": "generate",
      "template": "txt2img",
      "template_token": "<txt2img 令牌>",
      "params": {
        "prompt": "a cat"
      }
    },
    {
      "id": "upscale",
      "template": "upscale",
      "template_token": "<upscale 令牌>",
      "params": {
        "image": "@{step://generate/%E8%BE%93%E5%87%BA%E5%9B%BE%E7%89%87/0}",
        "scale": 2
      }
    }
  ]
}
```

成功时，每一步都会返回与 `run_template()` 相同结构的完整输出：

```json
{
  "status": "completed",
  "steps": [
    {
      "id": "generate",
      "template": "txt2img",
      "status": "completed",
      "outputs": {
        "输出图片": {
          "type": "image",
          "url": "http://127.0.0.1:8188/view?filename=generated.png&type=output",
          "ref": "result://generate-run-id/%E8%BE%93%E5%87%BA%E5%9B%BE%E7%89%87/0",
          "markdown": "![输出图片](http://127.0.0.1:8188/view?filename=generated.png&type=output)"
        }
      }
    },
    {
      "id": "upscale",
      "template": "upscale",
      "status": "completed",
      "outputs": {
        "输出图片": {
          "type": "image",
          "url": "http://127.0.0.1:8188/view?filename=upscaled.png&type=output",
          "ref": "result://upscale-run-id/%E8%BE%93%E5%87%BA%E5%9B%BE%E7%89%87/0",
          "markdown": "![输出图片](http://127.0.0.1:8188/view?filename=upscaled.png&type=output)"
        }
      }
    }
  ]
}
```

说明：

- `timeout_per_step` 是每一步超时时间，单位秒。
- 互不引用的步骤就是相互独立的任务。
- `run_templates()` 内部使用 `step://<步骤 id>/<输出名>/<索引>` 引用。
- 普通 `run_template()` 返回的引用使用 `result://`。
- 每个 step 都包含 `id`、`template`，以及和单模板执行一致的 `status`、`outputs`、`error`、`run_id` 等结果字段。
- 顶层只描述流水线整体状态，不重复返回最后一步输出。

## `upload_image(source)`

上传用户提供的新图片到 ComfyUI。

支持来源：

- 本地路径：`E:/photos/input.png`
- HTTP URL：`https://example.com/image.png`
- Base64：`data:image/png;base64,iVBOR...`

上传时会保留原扩展名并生成唯一文件名，文件保存在 ComfyUI 的
`input/mcp_cache` 目录中。成功响应只有模板入参需要的路径和提示：

```json
{
  "image": "mcp_cache/mcp_4b2f...a91c.png",
  "tip": "..."
}
```

`image` 的值可直接作为模板图片参数。提示中的 ref 用法包括：

- 本地：`{"image": "@{C:/images/input.png}"}`
- `file://`：`{"image": "@{file:///C:/images/input.png}"}`
- 远程：`{"image": "@{https://example.com/input.png}"}`
- Base64：`{"image": "@{data:image/png;base64,...}"}`
- 上一次 `run_template` 输出：`@{result://<run-id>/<output>/0}`
- `run_templates` 前一步输出：`@{step://<step-id>/<output>/0}`

模板参数通常不需要先调用 `upload_image`，直接传图片 ref 即可。


## `list_models(folder="", keywords="")`

查询 ComfyUI 模型目录或目录中的模型文件。

- 不传 `folder`：返回可查询的模型目录。
- 传 `folder`：返回该目录下的模型文件，例如 `checkpoints`、`loras`、`vae`、`controlnet`。
- `keywords`：可选搜索表达式，大小写不敏感。空格或 `&` 表示 AND，`|` 表示 OR，
  `&` 优先于 `|`；例如 `foo&bar|baz` 表示 `(foo AND bar) OR baz`。

## `get_template_result(name, run_id, wait=false, timeout=300)`

查询执行状态或继续等待结果。

- `wait=false`：立即返回当前状态，适合轮询。
- `wait=true`：阻塞等待直到完成或超时。
- `timeout`：等待超时时间，单位秒。

## ComfyUI 前端管理

点击 ComfyUI 顶部工具栏的插件图标打开管理弹窗，所有模板管理和运行设置都在弹窗内完成。

### 模板

- **模板列表**：搜索、**+ 从工作流新建**、**编辑**、**重新生成 API Prompt**、**启用/禁用**、**删除**
- **从工作流新建**：选择 ComfyUI 已保存的工作流 -> 前端把工作流转成 API Prompt -> 进入绑定编辑器
- **模板编辑器**：
  - **基本信息**：模板名（创建后不可修改）、标题、描述
  - **输入绑定**：左侧按标题/类名/key 搜索节点并勾选控件；右侧编辑对外名称和默认值。类型自动推断为 `string / number / boolean / object / array`，同时保留 `widget_type` 供运行时强制转换
  - **输出绑定**：勾选节点并设置对外名称，输出按节点提取
  - **模板文档**：添加/编辑/删除多份 Markdown 文档，保存到模板 JSON 的 `docs` 字段
- **工作流变更后**：点击「重新生成 API Prompt」或编辑器里的「从工作流重新加载」，已有绑定按 `(api_key, widget)` 自动重匹配，失效项会标红提示
- **自动随机**：控件名或对外名称为 `seed` 的输入默认自动随机（也可在模板 JSON 里给输入加 `"auto_random": true`），`get_template()` 不会把它暴露给 AI

### 设置

弹窗的「设置」页保存到插件目录的 `mcp_settings.json`（可用 `MCP_SETTINGS_FILE` 覆盖），修改后立即持久化：

- **模板运行超时**：`run_template(wait=true)` / `get_template_result` 的默认等待超时
- **最大同时运行数量**：限制 ComfyUI 队列中运行中 + 排队中的任务数，`-1` 表示不限制
- **要求模板令牌 / 最大使用次数 / 有效时间**：要求执行前先调用 `get_template()` 获取令牌，令牌达到次数或时间任一限制即失效
- **启用更新模板文档**：允许 `update_template_doc` 修改模板文档
- **暴露模板编写指南工具**：控制 `get_template_authoring_guide` 是否出现在 MCP 工具列表中（默认开启）
- **图片嵌入工作流**：把原始工作流与 API Prompt 写入生成图片的元数据
- **启用 HTTP 工具接口 / HTTP 工具接口令牌**：控制 `/mcp-server/api/tools/*` 是否开启及可选 Bearer 鉴权，详见 [HTTP 工具接口](./http.md)
- **维护 → 一键清除所有上传图片**：清空 ComfyUI `input/mcp_cache` 目录

### 模板与数据格式

- 模板以 `api_prompt` 的 `(api_key, widget)` 作为绑定锚点；`workflow` 仅作为不透明数据保存（用于图片元数据），不参与解析，也不会回写用户工作流文件
- 模板文件位于 `templates/<模板名>.json`，`schema_version` 为 `2`，字段包括 `title`、`description`、`disabled`、`docs`、`api_prompt`、`inputs`、`outputs`、`workflow`
- 导出模板压缩包可调用 `GET <ComfyUI 地址>/mcp-server/api/templates/export`，压缩包只包含模板文件：

```text
mcp-templates.zip
└── templates/
    ├── txt2img.json
    └── upscale.json
```
