from __future__ import annotations

import tempfile
import unittest
from io import BytesIO
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

import api.server as server


class AnalysisApiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)
        self.updated_dir = self.base_path / "updated"
        self.output_dir = self.base_path / "output"
        self.updated_dir.mkdir()
        self.output_dir.mkdir()
        self.original_updated_dir = server.updated_dir
        self.original_output_dir = server.output_dir
        server.updated_dir = self.updated_dir
        server.output_dir = self.output_dir
        self.client_context = TestClient(server.app)
        self.client = self.client_context.__enter__()
        self.thread_id = "api_integration_qa"

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)
        server.updated_dir = self.original_updated_dir
        server.output_dir = self.original_output_dir
        self.temp_dir.cleanup()

    @staticmethod
    def _csv_bytes(rows: list[dict[str, object]]) -> bytes:
        buffer = BytesIO()
        pd.DataFrame(rows).to_csv(buffer, index=False, encoding="utf-8-sig")
        return buffer.getvalue()

    def _save_config(self, strategy: str) -> dict:
        payload = {
            "dedup_strategy": strategy,
            "refund_warning": 0.1,
            "refund_critical": 0.2,
            "store_gap_ratio": 0.25,
            "field_mappings": {
                "orders-a.csv": {
                    "order_id": "订单编号X",
                    "order_time": "日期X",
                    "sales_amount": "金额X",
                    "refund_amount": "退款X",
                    "product_name": "商品X",
                    "store_name": "店铺X",
                },
                "orders-b.csv": {
                    "order_id": "订单编号X",
                    "order_time": "日期X",
                    "sales_amount": "金额X",
                    "refund_amount": "退款X",
                    "product_name": "商品X",
                    "store_name": "店铺X",
                },
            },
        }
        response = self.client.put(
            f"/api/tasks/{self.thread_id}/analysis-config",
            json=payload,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["config"]

    def test_config_upload_profiles_history_and_delete(self) -> None:
        default_response = self.client.get(f"/api/tasks/{self.thread_id}/analysis-config")
        self.assertEqual(default_response.status_code, 200)
        self.assertEqual(default_response.json()["config"]["dedup_strategy"], "exact")

        first_rows = [
            {"订单编号X": "A001", "日期X": "2026-08-01", "金额X": 100, "退款X": 0, "商品X": "键盘", "店铺X": "直营网店"},
            {"订单编号X": "A001", "日期X": "2026-08-01", "金额X": 100, "退款X": 0, "商品X": "键盘", "店铺X": "直营网店"},
            {"订单编号X": "A002", "日期X": "2026-08-02", "金额X": 200, "退款X": 0, "商品X": "鼠标", "店铺X": "直营网店"},
        ]
        second_rows = [
            {"订单编号X": "A001", "日期X": "2026-08-01", "金额X": 200, "退款X": 0, "商品X": "键盘套装", "店铺X": "平台店"},
            {"订单编号X": "A003", "日期X": "2026-08-03", "金额X": 50, "退款X": 0, "商品X": "鼠标垫", "店铺X": "平台店"},
        ]
        upload_response = self.client.post(
            "/api/upload",
            data={"thread_id": self.thread_id},
            files=[
                ("files", ("orders-a.csv", self._csv_bytes(first_rows), "text/csv")),
                ("files", ("orders-b.csv", self._csv_bytes(second_rows), "text/csv")),
            ],
        )
        self.assertEqual(upload_response.status_code, 200, upload_response.text)
        self.assertEqual(upload_response.json()["data_files"], ["orders-a.csv", "orders-b.csv"])

        exact_config = self._save_config("exact")
        self.assertEqual(exact_config["dedup_strategy"], "exact")
        exact_response = self.client.get(
            f"/api/tasks/{self.thread_id}/data-profiles",
            params={"query": "分析 2026 年 8 月订单"},
        )
        self.assertEqual(exact_response.status_code, 200, exact_response.text)
        exact_body = exact_response.json()
        self.assertEqual(exact_body["cross_file_summary"]["totals"]["order_count"], 4)
        self.assertEqual(exact_body["cross_file_summary"]["totals"]["sales_amount"], 550.0)
        self.assertEqual(exact_body["profiles"][0]["detected_fields"]["sales_amount"]["source"], "manual")
        self.assertEqual(exact_body["profiles"][0]["deduplication"]["removed_rows"], 1)

        first_export = self.client.post(
            f"/api/tasks/{self.thread_id}/analysis-export",
            json={"query": "分析 2026 年 8 月订单", "output_format": "markdown"},
        )
        self.assertEqual(first_export.status_code, 200, first_export.text)
        self.assertEqual(first_export.json()["cross_file_summary"]["totals"]["sales_amount"], 550.0)

        order_config = self._save_config("order_id")
        self.assertEqual(order_config["dedup_strategy"], "order_id")
        order_response = self.client.get(
            f"/api/tasks/{self.thread_id}/data-profiles",
            params={"query": "分析 2026 年 8 月订单"},
        )
        self.assertEqual(order_response.status_code, 200, order_response.text)
        order_body = order_response.json()
        self.assertEqual(order_body["cross_file_summary"]["totals"]["order_count"], 3)
        self.assertEqual(order_body["cross_file_summary"]["totals"]["sales_amount"], 350.0)
        self.assertEqual(order_body["cross_file_summary"]["deduplication"]["cross_file_removed_orders"], 1)

        second_export = self.client.post(
            f"/api/tasks/{self.thread_id}/analysis-export",
            json={"query": "按订单号去重分析", "output_format": "markdown"},
        )
        self.assertEqual(second_export.status_code, 200, second_export.text)
        second_body = second_export.json()
        self.assertEqual(len(second_body["history"]), 2)
        self.assertEqual(len(second_body["history_trend"]), 2)
        self.assertEqual(second_body["history_trend"][-1]["sales_amount_change"], -200.0)
        self.assertEqual(second_body["history_trend"][-1]["order_count_change"], -1)

        history_id = second_body["history"][0]["id"]
        delete_response = self.client.delete(
            f"/api/tasks/{self.thread_id}/analysis-history/{history_id}"
        )
        self.assertEqual(delete_response.status_code, 200, delete_response.text)
        self.assertEqual(len(delete_response.json()["history"]), 1)

        history_response = self.client.get(f"/api/tasks/{self.thread_id}/analysis-history")
        self.assertEqual(history_response.status_code, 200)
        self.assertEqual(len(history_response.json()["history"]), 1)
        report_path = self.output_dir / f"session_{self.thread_id}" / "data-analysis-report.md"
        self.assertTrue(report_path.is_file())
        self.assertIn("数据质量与统计口径", report_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()