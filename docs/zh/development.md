# 开发说明

[← 返回 README](../../README.md) | [文档索引](../README.md) | [工具参考](./tools.md) | [故障排查](./troubleshooting.md)

## 目录结构

```text
ComfyUI-APP-MCP/
├── __init__.py          # ComfyUI 插件入口，启动 MCP 服务
├── server.py            # MCP 工具定义与工具可见性过滤
├── authoring_guide.py   # 模板编写指南纯文本生成（get_template_authoring_guide）
├── migration.py         # 旧版模板（schema v1→v2）与旧设置一次性迁移
├── standalone.py        # 独立 MCP HTTP 服务入口
├── config.py            # JSON 配置、环境变量、运行设置持久化
├── template_manager.py  # 模板 CRUD、绑定目录（api_prompt）、执行引擎
├── comfyui_client.py    # ComfyUI HTTP 客户端
├── routes.py            # ComfyUI 前端 API 路由与 MCP 代理
├── js/                  # ComfyUI 前端插件（Preact + htm，顶部工具栏入口）
├── docs/                # 详细文档
├── templates/           # 模板 JSON 存储目录，Git 忽略
├── mcp_settings.json    # 弹窗设置持久化文件，Git 忽略
└── TEST_PLAN.md         # 手动测试计划
```

## 常用命令

安装依赖：

```bash
python -m pip install -r requirements.txt
```

独立启动：

```bash
python standalone.py --config standalone_example/mcp.config.json
```

Python 语法检查：

```bash
python -m compileall .
```

## 前端开发

前端代码位于 `js/`，使用 Preact + htm（vendored 在 `js/lib/vendor/`），不依赖 ComfyUI 原生 DOM 组件：

- `js/lib/preact.js`：导出 `html` 模板标签与 hooks
- `js/core/`：HTTP 封装、国际化、浏览器端工作流转 API Prompt（`app.graphToPrompt`）
- `js/ui/`：`Modal.js`（自绘弹窗）、`Panel.js`（顶部弹窗骨架）、`TemplateList.js`、`TemplateEditor.js`、`SettingsPage.js`
- `js/style.css`：基于 ComfyUI CSS 变量的分层 surface 样式
- `js/index.js`：通过 `actionBarButtons` 注册顶部工具栏图标按钮，打开管理弹窗

ComfyUI 会直接加载 `js/` 文件，没有单独构建步骤。模板绑定只依赖 `api_prompt` 的 `(api_key, widget)`，不要重新引入对 UI 工作流序列化结构的解析。

## 测试建议

项目主要依赖手动集成测试。重点覆盖：

- 模板创建、编辑绑定/文档、重新生成 API Prompt、禁用、删除
- 旧模板与旧设置迁移（`migration.py`）
- 设置弹窗保存与持久化（`mcp_settings.json`）
- `get_template_authoring_guide()` 与设置开关的暴露/隐藏
- `list_templates()`、`get_template()`、`run_template()`
- `run_templates()` 多任务执行与多步绑定
- `upload_image()` 本地路径、URL、base64
- 生成超时后 `get_template_result()`
- 独立 MCP 服务与媒体代理

更完整场景见 `TEST_PLAN.md`。

## 提交建议

- 用户可见行为变更同步更新 `README.md` 和 `README_EN.md`。
- 弹窗 UI 变更建议附截图。
- 不提交本地凭据、`mcp_enabled.json`、`mcp_settings.json` 或生成的 `templates/`。
