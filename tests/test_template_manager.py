import base64
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import template_manager as tm


class OutputRefTests(unittest.TestCase):
    def test_roundtrip_ascii(self) -> None:
        ref = tm._build_output_ref("result", "abc-123", "image", 0)
        self.assertEqual(tm._parse_output_ref(ref, "result"), ("abc-123", "image", 0))

    def test_roundtrip_cjk_output_name(self) -> None:
        ref = tm._build_output_ref("result", "abc-123", "输出图片", 2)
        self.assertEqual(
            tm._parse_output_ref(ref, "result"), ("abc-123", "输出图片", 2)
        )

    def test_roundtrip_special_chars(self) -> None:
        ref = tm._build_output_ref("step", "gen/1:a", "out put", 1)
        self.assertEqual(tm._parse_output_ref(ref, "step"), ("gen/1:a", "out put", 1))

    def test_wrong_scheme_rejected(self) -> None:
        ref = tm._build_output_ref("step", "gen", "out", 0)
        with self.assertRaises(ValueError):
            tm._parse_output_ref(ref, "result")

    def test_bad_index_rejected(self) -> None:
        with self.assertRaises(ValueError):
            tm._parse_output_ref("result://abc/out/xyz", "result")


class ExternalImageRefTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_base64_image_source(self) -> None:
        source = "data:image/png;base64," + base64.b64encode(b"png-bytes").decode()
        filename, image_bytes = await tm.read_image_source(source)
        self.assertEqual(filename, "upload.png")
        self.assertEqual(image_bytes, b"png-bytes")

    async def test_read_file_uri(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.png"
            path.write_bytes(b"image")
            filename, image_bytes = await tm.read_image_source(path.as_uri())
        self.assertEqual(filename, "input.png")
        self.assertEqual(image_bytes, b"image")

    async def test_external_ref_is_uploaded(self) -> None:
        client = SimpleNamespace(upload_image_bytes=AsyncMock(return_value={"name": "mcp_input.png"}))
        with patch.object(tm, "_comfyui_client", return_value=client):
            value = await tm._substitute_string("before @{data:image/png;base64,aW1hZ2U=} after")
        self.assertEqual(value, "before mcp_input.png after")
        client.upload_image_bytes.assert_awaited_once()

    async def test_nested_duplicate_refs_are_uploaded_once(self) -> None:
        client = SimpleNamespace(upload_image_bytes=AsyncMock(return_value={"name": "mcp_input.png"}))
        source = "data:image/png;base64,aW1hZ2U="
        with patch.object(tm, "_comfyui_client", return_value=client):
            value = await tm._apply_inline_refs({"a": f"@{{{source}}}", "b": f"@{{{source}}}"})
        self.assertEqual(value, {"a": "mcp_input.png", "b": "mcp_input.png"})
        client.upload_image_bytes.assert_awaited_once()


class TemplateFilenameTests(unittest.TestCase):
    def test_plain_name(self) -> None:
        self.assertEqual(tm._template_filename("txt2img"), "txt2img.json")

    def test_cjk_name(self) -> None:
        self.assertEqual(tm._template_filename("文生图"), "文生图.json")

    def test_path_traversal_neutralized(self) -> None:
        filename = tm._template_filename("../../etc/passwd")
        self.assertNotIn("/", filename)
        self.assertNotIn("\\", filename)
        self.assertTrue(filename.endswith(".json"))

    def test_nested_workflow_name_flattened(self) -> None:
        self.assertEqual(tm._template_filename("sub/wf"), "sub_wf.json")

    def test_empty_name_rejected(self) -> None:
        with self.assertRaises(ValueError):
            tm._template_filename("")
        with self.assertRaises(ValueError):
            tm._template_filename("   ")

    def test_dot_names_rejected(self) -> None:
        with self.assertRaises(ValueError):
            tm._template_filename("..")


class PublicOutputNameTests(unittest.TestCase):
    def test_dedupes_aliases(self) -> None:
        outputs = {
            "保存图片_10_output": {"title": "保存图片", "type": "image"},
            "保存图片_11_output": {"title": "保存图片", "type": "image"},
        }
        aliases = tm.build_public_output_names(outputs)
        self.assertEqual(len(set(aliases.values())), 2)
        self.assertIn("保存图片", aliases.values())

    def test_strips_node_id_fragments(self) -> None:
        outputs = {"SaveImage_12_IMAGE": {"title": "", "type": "image"}}
        aliases = tm.build_public_output_names(outputs)
        self.assertEqual(aliases["SaveImage_12_IMAGE"], "SaveImage")


class ParamCoercionTests(unittest.TestCase):
    def test_int_from_string(self) -> None:
        self.assertEqual(tm._coerce_param_value("42", "INT"), 42)
        self.assertEqual(tm._coerce_param_value("2.0", "INT"), 2)

    def test_float_from_string(self) -> None:
        self.assertEqual(tm._coerce_param_value("1.5", "FLOAT"), 1.5)

    def test_boolean_from_string(self) -> None:
        self.assertIs(tm._coerce_param_value("true", "BOOLEAN"), True)
        self.assertIs(tm._coerce_param_value("off", "BOOLEAN"), False)

    def test_string_passthrough(self) -> None:
        self.assertEqual(tm._coerce_param_value("hello", "STRING"), "hello")
        self.assertEqual(tm._coerce_param_value(5, "COMBO"), 5)

    def test_invalid_int_raises(self) -> None:
        with self.assertRaises(ValueError):
            tm._coerce_param_value("not-a-number", "INT")

    def test_unknown_param_reported(self) -> None:
        inputs = {"提示词": {"type": "STRING"}, "steps": {"type": "INT"}}
        _, error = tm._validate_and_coerce_params(inputs, {"prompt": "cat"})
        self.assertIsNotNone(error)
        self.assertIn("prompt", error)
        self.assertIn("提示词", error)

    def test_valid_params_coerced(self) -> None:
        inputs = {"steps": {"type": "INT"}}
        params, error = tm._validate_and_coerce_params(inputs, {"steps": "30"})
        self.assertIsNone(error)
        self.assertEqual(params, {"steps": 30})

    def test_seed_always_allowed(self) -> None:
        params, error = tm._validate_and_coerce_params({}, {"seed": 123})
        self.assertIsNone(error)
        self.assertEqual(params, {"seed": 123})


class CacheBoundTests(unittest.TestCase):
    def test_outputs_cache_is_bounded(self) -> None:
        tm._mcp_outputs_cache.clear()
        try:
            for i in range(tm._MCP_OUTPUTS_CACHE_MAX + 20):
                tm._cache_outputs(f"prompt-{i}", {})
            self.assertLessEqual(
                len(tm._mcp_outputs_cache), tm._MCP_OUTPUTS_CACHE_MAX
            )
            # Newest entries survive; oldest are evicted.
            self.assertIn(
                f"prompt-{tm._MCP_OUTPUTS_CACHE_MAX + 19}", tm._mcp_outputs_cache
            )
            self.assertNotIn("prompt-0", tm._mcp_outputs_cache)
        finally:
            tm._mcp_outputs_cache.clear()


class TemplateTokenSchemaTests(unittest.TestCase):
    def setUp(self) -> None:
        tm.template_token_store.clear()
        self.template = {
            "name": "demo.app",
            "title": "Demo",
            "description": "Initial guidance",
            "inputs": {"prompt": {"type": "STRING"}},
            "outputs": {},
            "workflow": {},
        }

    def tearDown(self) -> None:
        tm.template_token_store.clear()

    def test_disabled_response_does_not_issue_token(self) -> None:
        with patch.object(tm.config, "get_template_token_enabled", return_value=False):
            fields = tm.build_template_token_fields(self.template)
        self.assertEqual(fields, {"template_token_required": False})

    def test_enabled_response_issues_token_with_limits(self) -> None:
        with (
            patch.object(tm.config, "get_template_token_enabled", return_value=True),
            patch.object(tm.config, "get_template_token_max_uses", return_value=50),
            patch.object(tm.config, "get_template_token_ttl_hours", return_value=12),
        ):
            fields = tm.build_template_token_fields(self.template)
        self.assertTrue(fields["template_token_required"])
        self.assertEqual(fields["template_token_max_uses"], 50)
        self.assertTrue(fields["template_token"])

    def test_description_change_updates_schema_revision(self) -> None:
        first = tm.build_template_schema_revision(self.template)
        self.template["description"] = "Updated guidance"
        second = tm.build_template_schema_revision(self.template)
        self.assertNotEqual(first, second)


class TemplateTokenIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        tm.template_token_store.clear()
        self.template = {
            "name": "demo.app",
            "title": "Demo",
            "description": "Generate a demo image",
            "inputs": {
                "prompt": {
                    "type": "STRING",
                    "default": "",
                    "node_id": 1,
                    "widget": "prompt",
                }
            },
            "outputs": {},
            "workflow": {},
            "api_prompt": {"1": {"inputs": {"prompt": ""}}},
        }

    def tearDown(self) -> None:
        tm.template_token_store.clear()

    def _issue(self, max_uses: int = 1) -> str:
        return tm.template_token_store.issue(
            self.template["name"],
            tm.build_template_schema_revision(self.template),
            max_uses=max_uses,
            ttl_seconds=3600,
        )["template_token"]

    async def test_missing_token_returns_structured_recovery(self) -> None:
        with (
            patch.object(tm, "get_template", return_value=self.template),
            patch.object(tm.config, "get_template_token_enabled", return_value=True),
            patch.object(tm.config, "get_template_token_max_uses", return_value=1),
            patch.object(tm.config, "get_template_token_ttl_hours", return_value=1),
        ):
            result = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                enforce_template_token=True,
            )

        self.assertEqual(result["error_code"], "TEMPLATE_TOKEN_REQUIRED")
        self.assertEqual(result["recovery"]["tool"], "get_template")
        self.assertIn("read the current template information", result["error"])
        self.assertIn(
            "read the current template information",
            result["recovery"]["instruction"],
        )

    async def test_disabled_protection_preserves_existing_execution(self) -> None:
        client = SimpleNamespace(
            queue_prompt=AsyncMock(return_value={"prompt_id": "prompt-disabled"}),
        )
        with (
            patch.object(tm, "get_template", return_value=self.template),
            patch.object(tm.config, "get_template_token_enabled", return_value=False),
            patch.object(tm.config, "get_embed_workflow_metadata", return_value=False),
            patch.object(tm, "_comfyui_client", return_value=client),
            patch.object(tm, "_enforce_queue_capacity", AsyncMock(return_value=None)),
            patch.object(
                tm,
                "_wait_for_result",
                AsyncMock(return_value={"status": "completed", "outputs": {}}),
            ),
        ):
            result = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                enforce_template_token=True,
            )

        self.assertEqual(result["status"], "completed")
        self.assertNotIn("template_token_remaining_uses", result)

    async def test_successful_queue_consumes_one_use(self) -> None:
        token = self._issue()
        client = SimpleNamespace(
            queue_prompt=AsyncMock(return_value={"prompt_id": "prompt-1"}),
        )
        with (
            patch.object(tm, "get_template", return_value=self.template),
            patch.object(tm.config, "get_template_token_enabled", return_value=True),
            patch.object(tm.config, "get_template_token_max_uses", return_value=1),
            patch.object(tm.config, "get_template_token_ttl_hours", return_value=1),
            patch.object(tm.config, "get_embed_workflow_metadata", return_value=False),
            patch.object(tm, "_comfyui_client", return_value=client),
            patch.object(tm, "_enforce_queue_capacity", AsyncMock(return_value=None)),
            patch.object(
                tm,
                "_wait_for_result",
                AsyncMock(return_value={"status": "completed", "outputs": {}}),
            ),
        ):
            result = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                template_token=token,
                enforce_template_token=True,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["template_token_remaining_uses"], 0)

    async def test_failed_queue_submission_releases_reserved_use(self) -> None:
        token = self._issue()
        client = SimpleNamespace(
            queue_prompt=AsyncMock(side_effect=[{}, {"prompt_id": "prompt-2"}]),
        )
        with (
            patch.object(tm, "get_template", return_value=self.template),
            patch.object(tm.config, "get_template_token_enabled", return_value=True),
            patch.object(tm.config, "get_template_token_max_uses", return_value=1),
            patch.object(tm.config, "get_template_token_ttl_hours", return_value=1),
            patch.object(tm.config, "get_embed_workflow_metadata", return_value=False),
            patch.object(tm, "_comfyui_client", return_value=client),
            patch.object(tm, "_enforce_queue_capacity", AsyncMock(return_value=None)),
            patch.object(
                tm,
                "_wait_for_result",
                AsyncMock(return_value={"status": "completed", "outputs": {}}),
            ),
        ):
            failed = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                template_token=token,
                enforce_template_token=True,
            )
            retried = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                template_token=token,
                enforce_template_token=True,
            )

        self.assertIn("error", failed)
        self.assertEqual(retried["status"], "completed")
        self.assertEqual(retried["template_token_remaining_uses"], 0)

    async def test_invalid_params_do_not_consume_use(self) -> None:
        token = self._issue()
        client = SimpleNamespace(
            queue_prompt=AsyncMock(return_value={"prompt_id": "prompt-valid"}),
        )
        with (
            patch.object(tm, "get_template", return_value=self.template),
            patch.object(tm.config, "get_template_token_enabled", return_value=True),
            patch.object(tm.config, "get_template_token_max_uses", return_value=1),
            patch.object(tm.config, "get_template_token_ttl_hours", return_value=1),
            patch.object(tm.config, "get_embed_workflow_metadata", return_value=False),
            patch.object(tm, "_comfyui_client", return_value=client),
            patch.object(tm, "_enforce_queue_capacity", AsyncMock(return_value=None)),
            patch.object(
                tm,
                "_wait_for_result",
                AsyncMock(return_value={"status": "completed", "outputs": {}}),
            ),
        ):
            invalid = await tm.execute_template(
                "demo.app",
                {"wrong": "cat"},
                template_token=token,
                enforce_template_token=True,
            )
            valid = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                template_token=token,
                enforce_template_token=True,
            )

        self.assertIn("Unknown parameter", invalid["error"])
        self.assertEqual(valid["template_token_remaining_uses"], 0)

    async def test_queue_full_does_not_consume_use(self) -> None:
        token = self._issue()
        client = SimpleNamespace(
            queue_prompt=AsyncMock(return_value={"prompt_id": "prompt-after-full"}),
        )
        capacity = AsyncMock(
            side_effect=[{"status": "queue_full", "error": "queue full"}, None]
        )
        with (
            patch.object(tm, "get_template", return_value=self.template),
            patch.object(tm.config, "get_template_token_enabled", return_value=True),
            patch.object(tm.config, "get_template_token_max_uses", return_value=1),
            patch.object(tm.config, "get_template_token_ttl_hours", return_value=1),
            patch.object(tm.config, "get_embed_workflow_metadata", return_value=False),
            patch.object(tm, "_comfyui_client", return_value=client),
            patch.object(tm, "_enforce_queue_capacity", capacity),
            patch.object(
                tm,
                "_wait_for_result",
                AsyncMock(return_value={"status": "completed", "outputs": {}}),
            ),
        ):
            rejected = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                template_token=token,
                enforce_template_token=True,
            )
            accepted = await tm.execute_template(
                "demo.app",
                {"prompt": "cat"},
                template_token=token,
                enforce_template_token=True,
            )

        self.assertEqual(rejected["status"], "queue_full")
        self.assertEqual(accepted["template_token_remaining_uses"], 0)

    async def test_pipeline_forwards_each_step_token(self) -> None:
        execute = AsyncMock(
            return_value={"status": "completed", "prompt_id": "prompt-3", "outputs": {}}
        )
        with patch.object(tm, "execute_template", execute):
            result = await tm.run_templates(
                {
                    "steps": [
                        {
                            "id": "generate",
                            "template": "demo.app",
                            "template_token": "step-token",
                            "params": {"prompt": "cat"},
                        }
                    ]
                }
            )

        self.assertEqual(result["status"], "completed")
        kwargs = execute.await_args.kwargs
        self.assertEqual(kwargs["template_token"], "step-token")
        self.assertTrue(kwargs["enforce_template_token"])


class BindingCatalogTests(unittest.TestCase):
    def test_catalog_flattens_api_prompt_and_skips_links(self) -> None:
        api_prompt = {
            "5": {
                "class_type": "KSamplerAdvanced",
                "_meta": {"title": "Sampler"},
                "inputs": {"steps": 24, "cfg": 7.5, "model": ["4", 0]},
            },
            "11:2": {
                "class_type": "CLIPTextEncode",
                "_meta": {"title": "Prompt"},
                "inputs": {"text": "a lighthouse", "clip": ["4", 1]},
            },
        }
        node_defs = {
            "KSamplerAdvanced": {
                "input": {
                    "required": {
                        "model": ["MODEL"],
                        "steps": ["INT", {"default": 20, "min": 1, "max": 100}],
                        "cfg": ["FLOAT", {"default": 8.0}],
                    }
                },
                "output": ["LATENT"],
                "output_name": ["LATENT"],
            },
            "CLIPTextEncode": {
                "input": {
                    "required": {
                        "text": ["STRING", {"default": "", "multiline": True}],
                        "clip": ["CLIP"],
                    }
                },
                "output": ["CONDITIONING"],
                "output_name": ["CONDITIONING"],
            },
        }

        nodes = tm.build_binding_catalog(api_prompt, node_defs)
        by_key = {node["api_key"]: node for node in nodes}

        self.assertEqual(set(by_key), {"5", "11:2"})
        sampler = by_key["5"]
        self.assertEqual(sampler["title"], "Sampler")
        self.assertEqual([w["name"] for w in sampler["widgets"]], ["steps", "cfg"])
        steps = sampler["widgets"][0]
        self.assertEqual(steps["default"], 24)
        self.assertEqual(steps["min"], 1)
        self.assertEqual(steps["max"], 100)
        self.assertEqual(sampler["outputs"], [{"index": 0, "name": "LATENT", "type": "LATENT"}])

        prompt_node = by_key["11:2"]
        self.assertTrue(prompt_node["is_subgraph"])
        self.assertEqual(prompt_node["widgets"][0]["name"], "text")
        self.assertEqual(prompt_node["widgets"][0]["default"], "a lighthouse")


class TemplateStorageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._dir = Path(self._tmp.name)
        self._patcher = patch.object(tm.config, "get_template_dir", return_value=self._dir)
        self._patcher.start()
        self._client = SimpleNamespace(save_workflow=AsyncMock())
        self._client_patcher = patch.object(tm, "_comfyui_client", return_value=self._client)
        self._client_patcher.start()

    def tearDown(self) -> None:
        self._client_patcher.stop()
        self._patcher.stop()
        self._tmp.cleanup()

    async def test_save_and_docs_crud(self) -> None:
        api_prompt = {"6": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024}}}
        saved = await tm.save_template(
            "demo",
            api_prompt=api_prompt,
            title="Demo",
            description="Desc",
            docs={"usage": "first"},
            inputs={
                "width": {
                    "api_key": "6",
                    "widget": "width",
                    "type": "INT",
                    "default": 1024,
                }
            },
            outputs={
                "image": {
                    "api_key": "6",
                    "type": "image",
                    "comfy_type": "IMAGE",
                    "title": "image",
                }
            },
        )
        self.assertEqual(saved["schema_version"], 2)
        self.assertEqual(tm.list_template_docs(saved), ["usage"])
        self.assertEqual(tm.read_template_doc("demo", "usage")["content"], "first")

        appended = await tm.update_template_doc("demo", "usage", "second", mode="append")
        self.assertEqual(appended["content"], "first\nsecond")
        updated = tm.get_template("demo")
        self.assertEqual(updated["docs"]["usage"], "first\nsecond")
        self.assertNotIn("workflow", updated)
        self._client.save_workflow.assert_not_awaited()

    async def test_save_requires_api_prompt(self) -> None:
        with self.assertRaises(ValueError):
            await tm.save_template("bad", api_prompt={})

    async def test_update_validates_inputs(self) -> None:
        await tm.save_template("demo", api_prompt={"1": {"class_type": "X", "inputs": {}}})
        with self.assertRaises(ValueError):
            tm.update_template("demo", {"inputs": {"bad": {"widget": "x"}}})

    def test_auto_random_flag_hides_seed_from_public_schema(self) -> None:
        template = {
            "name": "demo",
            "title": "",
            "description": "",
            "inputs": {
                "width": {"api_key": "1", "widget": "width", "type": "INT"},
                "noise": {"api_key": "1", "widget": "noise", "type": "INT", "auto_random": True},
                "seed": {"api_key": "1", "widget": "seed", "type": "INT"},
            },
            "outputs": {},
        }
        schema = tm.build_public_template_schema(template)
        self.assertEqual(list(schema["inputs"]), ["width"])


if __name__ == "__main__":
    unittest.main()
