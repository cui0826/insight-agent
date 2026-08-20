from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from api.context import reset_session_context, set_session_context, set_thread_context
from api.monitor import ConnectionManager, monitor
from api.session_store import SessionStore
from api.sources import SOURCE_SECTION_HEADING, append_source_references, format_source_references, normalize_tavily_sources
from tools.markdown_tools import generate_markdown


class SourceCitationFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)
        self.manager = ConnectionManager(SessionStore(self.base_path / "sessions.sqlite3"))
        self.thread_id = "source-test-thread"
        self.manager.start_task(self.thread_id, "测试联网来源", "markdown")
        monitor.set_websocket_manager(self.manager)
        self.session_token = set_session_context(str(self.base_path / "output"))
        self.thread_token = set_thread_context(self.thread_id)

    def tearDown(self) -> None:
        reset_session_context(self.session_token, self.thread_token)
        self.manager.store.close()
        self.temp_dir.cleanup()

    def test_tavily_sources_are_normalized_and_saved(self) -> None:
        raw_response = {
            "results": [
                {
                    "title": "官方资料：示例产品",
                    "url": "https://example.com/product#section",
                    "content": "  第一条来源摘要，包含可以核验的事实。  ",
                    "score": 0.913,
                    "published_date": "2026-08-01",
                },
                {
                    "title": "无效协议",
                    "url": "javascript:alert(1)",
                    "content": "不应进入任务来源。",
                },
            ]
        }
        sources = normalize_tavily_sources(raw_response, query="示例查询")
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["url"], "https://example.com/product")
        self.assertEqual(sources[0]["domain"], "example.com")
        self.assertEqual(sources[0]["provider"], "Tavily")

        monitor.report_sources(sources)
        state = self.manager.get_task(self.thread_id)
        self.assertEqual(len(state["sources"]), 1)
        self.assertEqual(state["sources"][0]["title"], "官方资料：示例产品")

    def test_markdown_report_contains_actual_source_appendix_once(self) -> None:
        monitor.report_sources(
            [
                {
                    "title": "来源一",
                    "url": "https://example.com/one",
                    "summary": "用于测试报告引用。",
                    "provider": "Tavily",
                }
            ]
        )
        result = generate_markdown.invoke(
            {"content": "# 研究结论\n\n结论正文。", "filename": "source-report", "path": "."}
        )
        self.assertIn("已成功生成", result)
        report = (self.base_path / "output" / "source-report.md").read_text(encoding="utf-8")
        self.assertIn(SOURCE_SECTION_HEADING, report)
        self.assertIn("https://example.com/one", report)
        self.assertEqual(report.count(SOURCE_SECTION_HEADING), 1)
        self.assertEqual(
            append_source_references(report, self.manager.get_sources(self.thread_id)).count(SOURCE_SECTION_HEADING),
            1,
        )
        citation_block = format_source_references(
            [
                {"title": "来源一", "url": "https://example.com/one"},
                {"title": "来源二", "url": "https://example.com/two"},
            ]
        )
        self.assertIn("\n1. [来源一]", citation_block)
        self.assertIn("\n2. [来源二]", citation_block)
        self.assertNotIn("\n\n2. [来源二]", citation_block)


if __name__ == "__main__":
    unittest.main()
