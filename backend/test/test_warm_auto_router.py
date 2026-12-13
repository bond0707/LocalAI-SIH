"""Run with python -m unittest discover -s backend/test from the project root."""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from open_webui.warm_auto_router import (
    Pipe,
    CATEGORY_CODING,
    CATEGORY_REASONING,
    CATEGORY_VISION,
    CATEGORY_GENERAL,
    _normalize_model_id,
    _is_warm_match,
    _extract_prompt_text,
)

# ---------------------------------------------------------------------------
# normalize_model_id
# ---------------------------------------------------------------------------


class TestNormalizeModelId(unittest.TestCase):
    def test_simple_tag(self):
        assert _normalize_model_id("deepseek-r1:8b") == ("deepseek-r1", "8b")

    def test_no_tag(self):
        assert _normalize_model_id("qwen3.5") == ("qwen3.5", "latest")

    def test_registry_prefix(self):
        assert _normalize_model_id("registry.ollama.ai/library/deepseek-r1:8b") == ("deepseek-r1", "8b")

    def test_uppercase_normalized(self):
        base, tag = _normalize_model_id("DeepSeek-R1:8B")
        assert base == "deepseek-r1"
        assert tag == "8b"


# ---------------------------------------------------------------------------
# _is_warm_match
# ---------------------------------------------------------------------------


class TestIsWarmMatch(unittest.TestCase):
    def test_exact_match(self):
        assert _is_warm_match("deepseek-r1:8b", ["deepseek-r1:8b"]) is True

    def test_registry_prefix_warm(self):
        assert _is_warm_match("deepseek-r1:8b", ["registry.ollama.ai/library/deepseek-r1:8b"]) is True

    def test_no_match(self):
        assert _is_warm_match("deepseek-r1:8b", ["smollm2:1.7b", "qwen3.5:4b"]) is False

    def test_different_tag_no_match(self):
        # candidate tag differs (9b vs 4b) - must NOT false positive as warm
        assert _is_warm_match("qwen3.5:9b", ["qwen3.5:4b"]) is False

    def test_empty_warm_list(self):
        assert _is_warm_match("smollm2:1.7b", []) is False


# ---------------------------------------------------------------------------
# _extract_prompt_text
# ---------------------------------------------------------------------------


class TestExtractPromptText(unittest.TestCase):
    def test_string_content(self):
        body = {"messages": [{"role": "user", "content": "Hello MRPL"}]}
        assert _extract_prompt_text(body["messages"]) == "Hello MRPL"

    def test_multimodal_content(self):
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Inspect this P&ID"},
                    {"type": "image_url", "image_url": "data:image/png;base64,..."},
                ],
            }
        ]
        assert _extract_prompt_text(messages) == "Inspect this P&ID"

    def test_last_user_message_wins(self):
        messages = [
            {"role": "user", "content": "First message"},
            {"role": "assistant", "content": "Response"},
            {"role": "user", "content": "Second message"},
        ]
        assert _extract_prompt_text(messages) == "Second message"

    def test_no_user_message(self):
        messages = [{"role": "system", "content": "You are an AI."}]
        assert _extract_prompt_text(messages) == ""


# ---------------------------------------------------------------------------
# Intent Classification
# ---------------------------------------------------------------------------


class TestClassifyIntent(unittest.TestCase):
    def test_code_fence(self):
        pipe = Pipe()
        assert pipe.classify_intent("```python\nprint('hello')\n```") == CATEGORY_CODING

    def test_language_name(self):
        pipe = Pipe()
        assert pipe.classify_intent("Write a Rust program to parse YAML") == CATEGORY_CODING

    def test_def_syntax(self):
        pipe = Pipe()
        assert pipe.classify_intent("def calculate_reynolds(v, d):") == CATEGORY_CODING

    def test_sql_syntax(self):
        pipe = Pipe()
        assert pipe.classify_intent("SELECT name FROM employees WHERE dept='ops'") == CATEGORY_CODING

    def test_error_trace(self):
        pipe = Pipe()
        assert pipe.classify_intent("I'm getting a TypeError: NoneType not subscriptable") == CATEGORY_CODING

    def test_git_command(self):
        pipe = Pipe()
        assert pipe.classify_intent("How do I git merge with no fast forward?") == CATEGORY_CODING

    def test_prove_theorem(self):
        pipe = Pipe()
        assert pipe.classify_intent("Prove that sqrt(2) is irrational") == CATEGORY_REASONING

    def test_arithmetic(self):
        pipe = Pipe()
        assert pipe.classify_intent("What is 125 * 45 / 3?") == CATEGORY_REASONING

    def test_algebra(self):
        pipe = Pipe()
        assert pipe.classify_intent("Solve for x: 3x + 15 = 45") == CATEGORY_REASONING

    def test_integral(self):
        pipe = Pipe()
        assert pipe.classify_intent("Calculate the integral of e^x from 0 to infinity") == CATEGORY_REASONING

    def test_general_approval_note(self):
        pipe = Pipe()
        assert pipe.classify_intent("Draft an approval note for safety valve replacement") == CATEGORY_GENERAL

    def test_general_mrpl_summary(self):
        pipe = Pipe()
        assert pipe.classify_intent("Tell me about MRPL refinery operations") == CATEGORY_GENERAL

    def test_empty_prompt(self):
        pipe = Pipe()
        assert pipe.classify_intent("") == CATEGORY_GENERAL

    def test_whitespace_only(self):
        pipe = Pipe()
        assert pipe.classify_intent("   ") == CATEGORY_GENERAL

    def test_vision_images_list(self):
        pipe = Pipe()
        messages = [{"role": "user", "content": "What is in this diagram?", "images": ["data:image/png;base64,..."]}]
        assert pipe.classify_intent("What is in this diagram?", messages=messages) == CATEGORY_VISION

    def test_vision_content_parts(self):
        pipe = Pipe()
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe the equipment in this photo"},
                    {"type": "image_url", "image_url": "data:image/png;base64,..."},
                ],
            }
        ]
        assert pipe.classify_intent("Describe the equipment in this photo", messages=messages) == CATEGORY_VISION


# ---------------------------------------------------------------------------
# Model Selection (synchronous helper, no async needed)
# ---------------------------------------------------------------------------


class TestSelectModelFromCandidates(unittest.TestCase):
    def test_reasoning_warm_hit(self):
        pipe = Pipe()
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_REASONING, ["deepseek-r1:8b"])
        assert model == "deepseek-r1:8b"
        assert is_warm is True

    def test_coding_warm_secondary(self):
        pipe = Pipe()
        # qwen3.5:9b is cold, but secondary candidate qwen3.5:4b is warm in VRAM.
        # Router skips cold 9b and selects warm 4b without thrashing GPU.
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_CODING, ["qwen3.5:4b"])
        assert model == "qwen3.5:4b"
        assert is_warm is True

    def test_general_cold_start(self):
        pipe = Pipe()
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_GENERAL, [])
        assert model == "smollm2:1.7b"
        assert is_warm is False

    def test_reasoning_cold_start(self):
        pipe = Pipe()
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_REASONING, [])
        assert model == "deepseek-r1:8b"
        assert is_warm is False

    def test_warm_priority_order(self):
        pipe = Pipe()
        # Both warm - first candidate wins
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_CODING, ["qwen3.5:4b", "qwen3.5:9b"])
        assert model == "qwen3.5:9b"  # 9b is first in CODER_MODELS
        assert is_warm is True

    def test_registry_prefix_warm(self):
        pipe = Pipe()
        model, is_warm = pipe.select_model_from_candidates(
            CATEGORY_REASONING, ["registry.ollama.ai/library/deepseek-r1:8b"]
        )
        assert model == "deepseek-r1:8b"
        assert is_warm is True

    def test_vision_cold_start(self):
        pipe = Pipe()
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_VISION, [])
        assert model == "qwen3.5:9b"
        assert is_warm is False

    def test_vision_warm_secondary(self):
        pipe = Pipe()
        # qwen3.5:9b is cold, but secondary candidate qwen3.5:4b is warm in VRAM
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_VISION, ["qwen3.5:4b"])
        assert model == "qwen3.5:4b"
        assert is_warm is True

    def test_vision_warm_first(self):
        pipe = Pipe()
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_VISION, ["qwen3.5:9b"])
        assert model == "qwen3.5:9b"
        assert is_warm is True

    def test_empty_candidates_fallback(self):
        pipe = Pipe()
        # Override CODER_MODELS to empty
        pipe.valves.CODER_MODELS = ""
        model, is_warm = pipe.select_model_from_candidates(CATEGORY_CODING, [])
        assert model == "smollm2:1.7b"
        assert is_warm is False
        # Restore
        pipe.valves = pipe.Valves()


# ---------------------------------------------------------------------------
# Async: get_warm_models graceful degradation
# ---------------------------------------------------------------------------


class TestGetWarmModels(unittest.IsolatedAsyncioTestCase):
    async def test_returns_empty_on_connection_error(self):
        pipe = Pipe()
        # Exercise the failure path without opening a port or sending a request.
        with patch.object(httpx.AsyncClient, 'get', new=AsyncMock(side_effect=httpx.ConnectError('offline'))):
            self.assertEqual(await pipe.get_warm_models(), [])


# ---------------------------------------------------------------------------
# Message Sanitization Tests
# ---------------------------------------------------------------------------


class TestSanitizeMessages(unittest.TestCase):
    def test_strip_internal_metadata_and_function_calls(self):
        raw = [
            {"role": "user", "content": "hello", "id": "123", "models": ["Auto"]},
            {"role": "assistant", "type": "function_call", "name": "terminal", "content": ""},
            {"role": "assistant", "content": "Hi there!", "statusHistory": []},
            {"role": "user", "content": [{"type": "text", "text": "Solve step by step"}]},
        ]
        from open_webui.warm_auto_router import _sanitize_messages

        clean = _sanitize_messages(raw)
        assert len(clean) == 3
        assert clean[0] == {"role": "user", "content": "hello"}
        assert clean[1] == {"role": "assistant", "content": "Hi there!"}
        assert clean[2] == {"role": "user", "content": "Solve step by step"}

    def test_multimodal_image_url_extracted_and_trimmed(self):
        from open_webui.warm_auto_router import _sanitize_messages

        raw = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this screenshot"},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAA"}},
                ],
            }
        ]
        clean = _sanitize_messages(raw)
        assert len(clean) == 1
        assert clean[0]["role"] == "user"
        assert clean[0]["content"] == "Describe this screenshot"
        assert clean[0]["images"] == ["iVBORw0KGgoAAAANSUhEUgAA"]

    def test_multimodal_image_without_text(self):
        from open_webui.warm_auto_router import _sanitize_messages

        raw = [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc123xyz"}},
                ],
            }
        ]
        clean = _sanitize_messages(raw)
        assert len(clean) == 1
        assert clean[0]["role"] == "user"
        assert clean[0]["content"] == ""
        assert clean[0]["images"] == ["abc123xyz"]

    def test_top_level_images_data_uri_cleaned(self):
        from open_webui.warm_auto_router import _sanitize_messages

        raw = [
            {
                "role": "user",
                "content": "Look at this",
                "images": ["data:image/png;base64,RAWBASE64HERE"],
            }
        ]
        clean = _sanitize_messages(raw)
        assert len(clean) == 1
        assert clean[0]["images"] == ["RAWBASE64HERE"]

    def test_files_with_image_type_extracted(self):
        from open_webui.warm_auto_router import _sanitize_messages

        raw = [
            {
                "role": "user",
                "content": "Analyze drawing",
                "files": [{"type": "image", "url": "data:image/png;base64,DRAWINGBASE64"}],
            }
        ]
        clean = _sanitize_messages(raw)
        assert len(clean) == 1
        assert clean[0]["images"] == ["DRAWINGBASE64"]

    def test_remote_reference_is_not_an_inline_image(self):
        from open_webui.warm_auto_router import _sanitize_messages

        messages = [
            {"role": "user", "content": "Local", "files": [{"type": "image", "url": "https://outside.invalid/a"}]}
        ]
        self.assertEqual(_sanitize_messages(messages), [{"role": "user", "content": "Local"}])
