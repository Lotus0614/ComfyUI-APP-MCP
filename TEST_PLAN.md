# ComfyUI MCP Server 测试计划

> 每次重大更新后，按本文档逐项测试，确保功能正常。

## 前置条件

- [ ] ComfyUI 已启动
- [ ] MCP 服务端点可访问：`http://127.0.0.1:<ComfyUI 端口>/app-mcp`
- [ ] 至少有一个可用模板（如 `anima mcp.app`）

---

## 零、插件地址检测

1. 不设置 `COMFYUI_URL`，使用 `python main.py --port 9000` 启动 ComfyUI。
2. 通过 `http://127.0.0.1:9000/app-mcp` 调用 `list_templates()` 和 `run_template()`。

**验证点：**
- [ ] 工作流列表、节点定义和队列访问不会连接 `8188`
- [ ] 模板可正常执行并返回结果
- [ ] 通过反向代理访问时，媒体结果使用 `X-Forwarded-Proto` 和 `X-Forwarded-Host` 生成公开地址
- [ ] 显式设置 `COMFYUI_URL` 后，该地址优先于自动检测值

---

## 一、基础查询

### 1.1 list_templates

```
调用: list_templates()
```

**验证点：**
- [ ] 返回 JSON 包含 `templates` 数组
- [ ] 每个模板只有 `name`、`title`
- [ ] 已禁用的模板不出现在列表中
- [ ] 模板数量 > 0

### 1.2 get_template

```
调用: get_template(name="anima mcp.app")
```

**验证点：**
- [ ] 返回 JSON 包含 `name`、`description`、`inputs`、`outputs`、`docs`
- [ ] `inputs` 是 dict，每个输入只有公共字段，如 `type`、`default`、`options`、`min`、`max`、`step`
- [ ] `outputs` 是 dict，每个输出只有 `type`
- [ ] 整个结果不包含 `node_id`、`api_key`、`widget`、`comfy_type`
- [ ] 输出名称不包含自动附加的节点 ID
- [ ] `docs` 是数组，包含模板 JSON 中 `docs` 字段的所有章节标题（旧模板由启动迁移从非 title/description 的 MarkdownNote 导入）
- [ ] description 不为空

### 1.3 get_template — 不存在的模板

```
调用: get_template(name="不存在的模板")
```

**验证点：**
- [ ] 返回 `{"error": "Template '不存在的模板' not found"}`

### 1.4 get_template — 已禁用的模板

```
调用: get_template(name="<已禁用的模板名>")
```

**验证点：**
- [ ] 返回 `{"error": "Template 'xxx' is disabled"}`

### 1.5 read_template_doc

```
调用: read_template_doc(name="anima mcp.app", title="usage")
```

**验证点：**
- [ ] 返回 JSON 包含 `template`、`title`、`content`
- [ ] `content` 为 Markdown 文本
- [ ] 如果文档不存在，返回合理的错误或空内容

### 1.6 list_models

```
调用: list_models()
```

**验证点：**
- [ ] 返回 `{"folders": [...]}` 格式
- [ ] 包含 `checkpoints`、`loras` 等常见目录

```
调用: list_models(folder="checkpoints")
```

**验证点：**
- [ ] 返回 `{"folder": "checkpoints", "models": [...]}`
- [ ] models 列表不为空
- [ ] `keywords="foo bar"` 与 `keywords="foo&bar"` 表示 AND
- [ ] `keywords="foo|bar"` 表示 OR，`&` 优先于 `|`

---

## 二、模板执行

### 2.1 基本执行（wait=true）

```
调用: run_template(
  name="anima mcp.app",
  params='{"提示词": "a cute anime girl with blue hair, simple background, detailed anime style"}'
)
```

**验证点：**
- [ ] 返回 JSON 包含 `status`、`outputs`
- [ ] `status` 为 `"completed"`
- [ ] 完成结果顶层不包含 `prompt_id` 或 `run_id`
- [ ] `outputs` 中至少有一个输出包含 `type`、`url`、`ref`
- [ ] 图片/音频输出包含 `markdown`
- [ ] `ref` 使用 `result://` 协议
- [ ] `url` 可以在浏览器中打开并显示图片
- [ ] 返回结果不包含 `filename`、`subfolder`、`item_type`

### 2.2 异步执行（wait=false）+ get_template_result

```
调用: run_template(
  name="anima mcp.app",
  params='{"提示词": "a cute anime girl, simple background"}',
  wait=false
)
```

**验证点：**
- [ ] 返回立即，不阻塞
- [ ] `status` 为 `"queued"`
- [ ] 包含有效的 `run_id`
- [ ] `outputs` 为空（未完成）

```
调用: get_template_result(
  name="anima mcp.app",
  run_id="<上一步的 run_id>",
  wait=true
)
```

**验证点：**
- [ ] 阻塞直到完成
- [ ] `status` 为 `"completed"`
- [ ] `outputs` 包含生成的媒体
- [ ] 输出包含 `result://` 引用

### 2.3 get_template_result — 轮询模式

```
调用: run_template(name="anima mcp.app", params='{"提示词": "..."}', wait=false)
循环调用: get_template_result(name="anima mcp.app", run_id="...", wait=false)
```

**验证点：**
- [ ] 第一次调用可能返回 `{"status": "pending"}` 或 `{"status": "running"}`
- [ ] 最终返回 `{"status": "completed"}`
- [ ] 完成后 `outputs` 包含生成的媒体

### 2.4 使用最快速度参数

```
调用: run_template(
  name="anima mcp.app",
  params='{"提示词": "a cute anime girl", "加速Lora强度": 1, "采样cfg": 1, "采样步数": 10}'
)
```

**验证点：**
- [ ] 执行成功
- [ ] 执行时间明显短于默认参数

---

## 三、内联引用（跨模板 @{ref}）

### 3.1 使用 result ref 进行放大

```
步骤1: run_template(name="anima mcp.app", params='{"提示词": "a cute anime girl"}')
步骤2: 用步骤1输出的 `ref`，在 params 里内联引用:
  run_template(
    name="anima 放大 mcp.app",
    params='{"输入图片": "@{result://<run-id>/<输出名>/0}", "降噪": 0.3}'
  )
```

**验证点：**
- [ ] 步骤2 不需要手动上传图片
- [ ] 步骤2 执行成功
- [ ] 输出图片分辨率大于原图
- [ ] 步骤2 输出包含新的 `ref`

### 3.2 使用内联引用进行加密

```
步骤1: run_template(name="anima mcp.app", params='{"提示词": "...", "加速Lora强度": 1, "采样cfg": 1, "采样步数": 10}')
步骤2: 用输出 ref，在 params 里内联引用:
  run_template(name="图片加密.app", params='{"image": "@{result://<run-id>/<输出名>/0}"}')
```

**验证点：**
- [ ] 加密后的图片是噪点/乱码图
- [ ] 执行成功

### 3.3 加密 → 解密完整流程

```
步骤1: 生成图片
步骤2: 加密（内联引用上一步输出）
步骤3: 解密（使用步骤2 的输出 ref）
```

**验证点：**
- [ ] 解密后的图片与原图一致
- [ ] 三步都执行成功

### 3.4 手动构造 result ref

```
步骤1: run_template(...) 获取输出名和 ref 格式
步骤2: 手动构造 `result://<run-id>/<输出名>/<索引>`
```

**验证点：**
- [ ] 手动构造的 ref 能正常工作

---

## 四、多任务与流水线（run_templates）

### 4.1 两个独立生成任务

```
调用: run_templates(pipeline='{
  "steps": [
    {"id": "cat", "template": "anima mcp.app", "params": {"提示词": "a cat"}},
    {"id": "dog", "template": "anima mcp.app", "params": {"提示词": "a dog"}}
  ]
}')
```

**验证点：**
- [ ] 两个任务都执行成功，不需要内联引用
- [ ] `steps` 数组有 2 个元素，每个 step 都包含完整 `outputs`
- [ ] 两个 step 返回各自生成的图片

### 4.2 两步流水线：生成 + 放大

```
调用: run_templates(pipeline='{
  "steps": [
    {
      "id": "generate",
      "template": "anima mcp.app",
      "params": {"提示词": "a cute anime girl, simple background, detailed anime style"}
    },
    {
      "id": "upscale",
      "template": "anima 放大 mcp.app",
      "params": {"输入图片": "@{step://generate/<输出名>/0}", "降噪": 0.3}
    }
  ]
}')
```

**验证点：**
- [ ] 返回 `{"status": "completed", "steps": [...]}`
- [ ] `steps` 数组有 2 个元素
- [ ] 每个 step 包含 `id`、`template`、`status`、`outputs`
- [ ] 所有 step 的 `status` 为 `"completed"`
- [ ] 每个 step 的 `outputs` 与单独调用 `run_template` 的输出格式一致
- [ ] 顶层不包含重复的 `outputs`
- [ ] 结果不包含 `final`、步骤 `params`、步骤 `prompt_id`

### 4.3 两步流水线：生成 + 加密

```
调用: run_templates(pipeline='{
  "steps": [
    {
      "id": "generate",
      "template": "anima mcp.app",
      "params": {"提示词": "...", "加速Lora强度": 1, "采样cfg": 1, "采样步数": 10}
    },
    {
      "id": "encrypt",
      "template": "图片加密.app",
      "params": {"image": "@{step://generate/<输出名>/0}"}
    }
  ]
}')
```

**验证点：**
- [ ] 执行成功
- [ ] 加密后的图片是噪点图

### 4.4 三步流水线：生成 + 加密 + 解密

```
调用: run_templates(pipeline='{
  "steps": [
    {"id": "generate", "template": "anima mcp.app", "params": {"提示词": "..."}},
    {"id": "encrypt", "template": "图片加密.app", "params": {"image": "@{step://generate/<输出名>/0}"}},
    {"id": "decrypt", "template": "图片解密.app", "params": {"image": "@{step://encrypt/<输出名>/0}"}}
  ]
}')
```

**验证点：**
- [ ] 三步都执行成功
- [ ] 解密后的图片与原图一致
- [ ] `steps` 数组有 3 个元素

### 4.5 流水线错误处理 — 无效模板

```
调用: run_templates(pipeline='{
  "steps": [
    {"id": "step1", "template": "不存在的模板", "params": {}}
  ]
}')
```

**验证点：**
- [ ] 返回 `{"status": "failed", "failed_step": "step1", "error": "..."}`
- [ ] `steps` 包含失败的 step，其 `status` 为 `"failed"`、`outputs` 为空并带有 `error`

### 4.6 流水线错误处理 — 重复 step id

```
调用: run_templates(pipeline='{
  "steps": [
    {"id": "same", "template": "anima mcp.app", "params": {"提示词": "..."}},
    {"id": "same", "template": "anima mcp.app", "params": {"提示词": "..."}}
  ]
}')
```

**验证点：**
- [ ] 返回错误信息包含 "Duplicate pipeline step id"

### 4.7 流水线错误处理 — 空 steps

```
调用: run_templates(pipeline='{"steps": []}')
```

**验证点：**
- [ ] 返回错误信息包含 "non-empty list"

---

## 五、输出格式验证

### 5.1 输出精简

对任意 `run_template` 或 `get_template_result` 的返回结果：

**验证点：**
- [ ] 单个媒体输出包含 `type`、`url`、`ref`、`markdown`
- [ ] 单个文本输出只包含 `type`、`value`、`ref`
- [ ] 多值输出使用 `items`，每个元素带自己的 `ref`
- [ ] 无 `output_name`、`node_id`、`title`、`filename`、`subfolder`、`item_type`
- [ ] 输出名称不包含节点 ID

### 5.2 ref 格式

对任意执行成功的返回结果：

**验证点：**
- [ ] 每个输出值包含 `ref`
- [ ] 普通执行输出使用 `result://<run-id>/<输出名>/<索引>`
- [ ] `ref` 中的输出名经过 URL 编码

### 5.3 run_templates 输出格式

**验证点：**
- [ ] 顶层只有流水线级 `status`、`steps`，失败时另有 `failed_step`、`error`
- [ ] 每个 step 包含 `id`、`template` 和单模板同结构的完整执行结果
- [ ] 每一步媒体输出包含 `type`、`url`、`ref`、`markdown`
- [ ] 每一步文本输出包含 `type`、`value`、`ref`，不包含 `markdown`
- [ ] 不存在 `final`

---

## 六、upload_image

模板图片参数也应覆盖直接图片 ref：

- [ ] `@{本地路径}`、`@{file://...}` 可以直接作为图片参数
- [ ] `@{https://...}` 可以直接作为图片参数
- [ ] `@{data:image/...;base64,...}` 可以直接作为图片参数
- [ ] `upload_image` 成功和失败响应都包含 `tip`，且提示本地、file URI、URL、Base64、result ref、step ref 的用法

### 6.1 上传本地文件

```
调用: upload_image(source="<本地图片路径>")
```

**验证点：**
- [ ] 返回仅包含 `image`、`tip`
- [ ] 返回的 `image` 可以作为模板的图片输入参数
- [ ] 返回的 `image` 格式为 `mcp_cache/mcp_<32位十六进制随机值>.<原扩展名>`
- [ ] 连续上传同一个文件两次，返回的 `image` 不同且两份文件都可用

### 6.2 上传 HTTP URL

```
调用: upload_image(source="https://example.com/image.png")
```

**验证点：**
- [ ] 下载并上传成功
- [ ] 返回唯一文件名并保留 `.png` 扩展名

### 6.3 上传 Base64

```
调用: upload_image(source="data:image/png;base64,iVBOR...")
```

**验证点：**
- [ ] 上传成功
- [ ] 返回唯一文件名并保留数据 URL 对应的扩展名

### 6.4 上传不存在的文件

```
调用: upload_image(source="E:/不存在的文件.png")
```

**验证点：**
- [ ] 返回错误信息

---

## 七、边界情况

### 7.1 无效 JSON 参数

```
调用: run_template(name="anima mcp.app", params='无效JSON')
```

**验证点：**
- [ ] 返回 `{"error": "Invalid params JSON: ..."}`

### 7.2 内联引用指向不存在的 step

```
调用: run_templates(pipeline='{
  "steps": [
    {"id": "use", "template": "图片加密.app", "params": {"image": "@{step://nonexistent/<输出名>/0}"}}
  ]
}')
```

**验证点：**
- [ ] 该 step 报错，错误信息包含 "unavailable"

### 7.3 无效 pipeline JSON

```
调用: run_templates(pipeline='无效JSON')
```

**验证点：**
- [ ] 返回 `{"error": "Invalid pipeline JSON: ..."}`

### 7.4 result ref 引用不存在的 run_id

```
调用: run_template(
  name="anima 放大 mcp.app",
  params='{"输入图片": "@{result://不存在的id/xxx/0}"}'
)
```

**验证点：**
- [ ] 返回错误信息包含 "unavailable"

### 7.5 result ref 引用不存在的 output

```
调用: run_template(
  name="anima 放大 mcp.app",
  params='{"输入图片": "@{result://<有效run-id>/不存在的output/0}"}'
)
```

**验证点：**
- [ ] 返回错误信息包含 "not found"

### 7.6 内联引用 index 越界

```
调用: run_template(
  name="anima 放大 mcp.app",
  params='{"输入图片": "@{result://<有效run-id>/<有效output>/999}"}'
)
```

**验证点：**
- [ ] 返回错误信息包含 "out of range"

---

## 八、快速回归清单

每次重大更新后，至少完成以下快速验证：

- [ ] `list_templates()` 返回模板列表
- [ ] `get_template("anima mcp.app")` 返回模板详情
- [ ] `run_template("anima mcp.app", '{"提示词": "test"}')` 生成图片成功
- [ ] 返回结果包含 `result://` 输出引用
- [ ] 返回结果中 `outputs` 无冗余字段
- [ ] 用输出 `ref` 执行放大模板成功
- [ ] `run_templates` 一次执行两个互不引用的独立任务成功
- [ ] `run_templates` 两步流水线成功
- [ ] 流水线使用 `step://` 引用，每一步都返回完整输出

---

## 九、模板管理与迁移（v2）

### 9.1 顶部弹窗与模板编辑

- [ ] 顶部工具栏出现插件图标按钮，点击打开管理弹窗（不占用 ComfyUI Settings）
- [ ] 模板列表显示 name 为主标题、title 为副标题、输入/输出数量；搜索、启用/禁用、删除正常
- [ ] 从工作流新建：选择工作流后能列出节点/控件，勾选后保存生成 `schema_version: 2` 模板文件
- [ ] 输入类型自动推断为基础类型，编辑器不提供手选类型；仅 `seed` 输入自动随机
- [ ] 新建时自动预填工作流中的 `title`/`description`/其它命名 MarkdownNote 文档
- [ ] 编辑已有模板不会覆盖已有标题/描述/文档；重新生成 API Prompt 后失效绑定标红
- [ ] 模板文档可在编辑器中增删改，保存后写入模板 JSON 的 `docs` 字段（不改写 ComfyUI 工作流文件）

### 9.2 设置持久化

- [ ] 弹窗设置页可加载/保存所有运行设置，保存后生成/更新 `mcp_settings.json`
- [ ] 重启 ComfyUI 后设置值保持
- [ ] 关闭「暴露模板编写指南工具」后 `tools/list` 不含 `get_template_authoring_guide`；重新开启后恢复

### 9.3 模板编写指南

- [ ] `get_template_authoring_guide()` 返回纯文本 Markdown，包含模板目录、设置文件、工作流目录、插件 API 地址等已解析路径
- [ ] 返回内容包含模板 JSON schema 示例、从工作流创建步骤、修改模板步骤

### 9.4 启动迁移

- [ ] 旧模板（无 `schema_version`）启动后自动升级为 v2：输入/输出类型为基础类型且保留 `widget_type`，`seed` 带 `auto_random`，命名 MarkdownNote 文档导入 `docs`
- [ ] 迁移后的旧模板无需重绑即可通过 `get_template` / `run_template` 正常执行
- [ ] 再次启动不会重复改写已迁移模板（幂等）
- [ ] `mcp_settings.json` 不存在时从 ComfyUI `user/default/comfy.settings.json` 导入旧 `MCPServer.*` 设置；已存在时不覆盖

---

## 附录：测试结果记录模板

```
日期: YYYY-MM-DD
版本/提交: xxx
测试人: xxx

| 测试项 | 结果 | 备注 |
|--------|------|------|
| 1.1 list_templates | ✅/❌ | |
| 1.2 get_template | ✅/❌ | |
| ... | ... | ... |

发现的问题:
- 
```
