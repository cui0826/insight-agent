from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from api.analysis_report import build_analysis_markdown, write_markdown_pdf
from api.data_profiler import (
    build_cross_file_summary,
    detect_analysis_anomalies,
    profile_data_file,
    query_data_file,
)
from api.server import (
    _compare_cross_file_summary,
    _history_trend,
    _load_analysis_history,
    _normalize_analysis_config,
    _save_analysis_history,
)


class AnalysisUpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)
        self.data_path = self.base_path / "orders.csv"
        pd.DataFrame(
            [
                {"订单号": "A001", "下单时间": "2026-07-03", "实付金额": 100, "退款金额": 0, "订单状态": "已完成", "商品名称": "键盘"},
                {"订单号": "A002", "下单时间": "2026-07-18", "实付金额": 200, "退款金额": 0, "订单状态": "已完成", "商品名称": "鼠标"},
                {"订单号": "A003", "下单时间": "2026-08-01", "实付金额": 100, "退款金额": 100, "订单状态": "已退款", "商品名称": "键盘"},
                {"订单号": "A004", "下单时间": "2026-08-06", "实付金额": 50, "退款金额": 0, "订单状态": "已完成", "商品名称": "鼠标垫"},
            ]
        ).to_csv(self.data_path, index=False, encoding="utf-8-sig")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_combines_period_product_and_refund_comparison_without_refund_filter(self) -> None:
        result = query_data_file(self.data_path, "对比 2026 年 7 月和 8 月键盘、鼠标退款情况")

        self.assertEqual(result["matched_rows"], 3)
        self.assertEqual([item["type"] for item in result["filters"]], ["period", "product"])
        self.assertEqual(result["filtered_profile"]["business_summary"]["refund_rate"], 0.3333)
        self.assertEqual([item["product"] for item in result["product_contributions"]], ["键盘", "鼠标"])
        self.assertEqual([item["sales_share"] for item in result["product_contributions"]], [0.5, 0.5])

    def test_product_change_waterfall_reconciles_to_total_change(self) -> None:
        result = query_data_file(self.data_path, "为什么 8 月销售额下降")
        waterfall = result["product_change_waterfall"]

        self.assertEqual(waterfall["previous_month"], "2026-07")
        self.assertEqual(waterfall["current_month"], "2026-08")
        self.assertEqual(waterfall["sales_change"], -150.0)
        self.assertEqual(sum(item["sales_change"] for item in waterfall["items"]), -150.0)
        self.assertEqual(waterfall["reconciled_change"], -150.0)

    def test_empty_filtered_result_does_not_fall_back_to_full_charts(self) -> None:
        result = query_data_file(self.data_path, "分析 2025 年 12 月")

        self.assertEqual(result["matched_rows"], 0)
        self.assertEqual(result["product_contributions"], [])
        self.assertIsNone(result["product_change_waterfall"])
        self.assertIsNone(result["contribution_basis"])
        self.assertIsNone(result["waterfall_basis"])

    def test_markdown_and_pdf_reports_are_generated(self) -> None:
        result = query_data_file(self.data_path, "对比 2026 年 7 月和 8 月键盘、鼠标退款情况")
        markdown = build_analysis_markdown(result["query"], [result])
        pdf_path = self.base_path / "analysis.pdf"

        self.assertIn("商品销售贡献", markdown)
        self.assertIn("商品销售额变化", markdown)
        write_markdown_pdf(markdown, pdf_path)
        self.assertTrue(pdf_path.is_file())
        self.assertGreater(pdf_path.stat().st_size, 0)
        self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF"))


    def test_custom_date_range_filters_rows_inclusively(self) -> None:
        result = query_data_file(self.data_path, "分析 2026-07-10 至 2026-08-01")

        self.assertEqual(result["matched_rows"], 2)
        self.assertEqual(result["filters"][0]["type"], "date_range")
        self.assertEqual(result["filters"][0]["date_from"], "2026-07-10")
        self.assertEqual(result["filters"][0]["date_to"], "2026-08-01")
        self.assertEqual(result["filtered_profile"]["business_summary"]["sales_amount"], 300.0)

    def test_cross_file_summary_aggregates_stores_and_detects_anomalies(self) -> None:
        north_path = self.base_path / "north.csv"
        south_path = self.base_path / "south.csv"
        pd.DataFrame(
            [
                {"订单号": "N001", "下单时间": "2026-08-01", "实付金额": 100, "退款金额": 0, "订单状态": "已完成", "商品名称": "键盘", "店铺名称": "华北店"},
                {"订单号": "N002", "下单时间": "2026-08-02", "实付金额": 200, "退款金额": 0, "订单状态": "已完成", "商品名称": "鼠标", "店铺名称": "华北店"},
            ]
        ).to_csv(north_path, index=False, encoding="utf-8-sig")
        pd.DataFrame(
            [
                {"订单号": "S001", "下单时间": "2026-08-01", "实付金额": 50, "退款金额": 50, "订单状态": "已退款", "商品名称": "键盘", "店铺名称": "华南店"},
            ]
        ).to_csv(south_path, index=False, encoding="utf-8-sig")

        summary = build_cross_file_summary(
            [query_data_file(north_path, "分析 2026 年 8 月"), query_data_file(south_path, "分析 2026 年 8 月")]
        )

        self.assertEqual(summary["file_count"], 2)
        self.assertEqual([item["name"] for item in summary["stores"]], ["华北店", "华南店"])
        self.assertEqual(summary["totals"]["order_count"], 3)
        self.assertEqual(summary["totals"]["sales_amount"], 350.0)
        self.assertEqual(summary["totals"]["refund_rate"], 0.3333)
        self.assertEqual({item["type"] for item in summary["anomalies"]}, {"refund_rate", "store_gap"})
        self.assertEqual(detect_analysis_anomalies({"refund_rate": 0.15})[0]["severity"], "warning")

    def test_report_contains_cross_file_anomaly_and_history_sections(self) -> None:
        result = query_data_file(self.data_path, "分析 2026 年 7 月和 8 月")
        cross_file_summary = build_cross_file_summary([result, result])
        comparison = {
            "previous_created_at": "2026-08-13T12:00:00+08:00",
            "order_count_change": 1,
            "sales_amount_change": 50.0,
            "refund_rate_change": 0.05,
        }

        markdown = build_analysis_markdown(result["query"], [result], cross_file_summary, comparison)

        self.assertIn("跨文件经营总览", markdown)
        self.assertIn("文件/店铺对比", markdown)
        self.assertIn("异常提醒", markdown)
        self.assertIn("与上次报告对比", markdown)

    def test_analysis_history_keeps_snapshots_and_compares_totals(self) -> None:
        session_dir = self.base_path / "session_history"
        session_dir.mkdir()
        first = {
            "id": "1",
            "created_at": "2026-08-13T12:00:00+08:00",
            "totals": {"order_count": 2, "sales_amount": 300.0, "refund_rate": 0.1},
        }
        second_summary = {
            "totals": {"order_count": 4, "sales_amount": 450.0, "refund_rate": 0.25},
        }

        saved = _save_analysis_history(session_dir, first)
        comparison = _compare_cross_file_summary(second_summary, saved[-1])

        self.assertEqual(_load_analysis_history(session_dir), [first])
        self.assertEqual(comparison["order_count_change"], 2)
        self.assertEqual(comparison["sales_amount_change"], 150.0)
        self.assertEqual(comparison["refund_rate_change"], 0.15)

    def test_quality_report_and_exact_dedup_are_explainable(self) -> None:
        duplicate_path = self.base_path / "duplicates.csv"
        rows = pd.DataFrame([
            {"订单号": "D001", "下单时间": "2026-08-01", "实付金额": 100, "退款金额": 0, "商品名称": "键盘"},
            {"订单号": "D001", "下单时间": "2026-08-01", "实付金额": 100, "退款金额": 0, "商品名称": "键盘"},
            {"订单号": "D002", "下单时间": "bad-date", "实付金额": "invalid", "退款金额": 200, "商品名称": "鼠标"},
        ])
        rows.to_csv(duplicate_path, index=False, encoding="utf-8-sig")

        profile = profile_data_file(duplicate_path, dedup_strategy="exact")

        self.assertEqual(profile["data_quality"]["exact_duplicate_rows"], 1)
        self.assertEqual(profile["data_quality"]["invalid_sales_rows"], 1)
        self.assertEqual(profile["data_quality"]["invalid_date_rows"], 1)
        self.assertEqual(profile["deduplication"]["removed_rows"], 1)
        self.assertEqual(profile["profiled_rows"], 2)
        self.assertLess(profile["data_quality"]["score"], 90)

    def test_manual_field_mapping_supports_nonstandard_columns(self) -> None:
        custom_path = self.base_path / "custom-columns.csv"
        pd.DataFrame([
            {"编号X": "M001", "日期X": "2026-08-01", "金额X": 88, "商品X": "耳机"},
            {"编号X": "M002", "日期X": "2026-08-02", "金额X": 112, "商品X": "音箱"},
        ]).to_csv(custom_path, index=False, encoding="utf-8-sig")
        mapping = {"order_id": "编号X", "order_time": "日期X", "sales_amount": "金额X", "product_name": "商品X"}

        profile = profile_data_file(custom_path, field_mapping=mapping)

        self.assertEqual(profile["business_summary"]["order_count"], 2)
        self.assertEqual(profile["business_summary"]["sales_amount"], 200.0)
        self.assertEqual(profile["detected_fields"]["sales_amount"]["source"], "manual")
        self.assertEqual(profile["field_mapping"]["product_name"], "商品X")

    def test_cross_file_order_id_dedup_recomputes_totals(self) -> None:
        first_path = self.base_path / "first.csv"
        second_path = self.base_path / "second.csv"
        pd.DataFrame([
            {"订单号": "X001", "下单时间": "2026-08-01", "实付金额": 100, "退款金额": 0, "商品名称": "键盘", "店铺名称": "A店"},
        ]).to_csv(first_path, index=False, encoding="utf-8-sig")
        pd.DataFrame([
            {"订单号": "X001", "下单时间": "2026-08-01", "实付金额": 100, "退款金额": 0, "商品名称": "键盘", "店铺名称": "B店"},
            {"订单号": "X002", "下单时间": "2026-08-02", "实付金额": 50, "退款金额": 0, "商品名称": "鼠标", "店铺名称": "B店"},
        ]).to_csv(second_path, index=False, encoding="utf-8-sig")

        analyses = [
            query_data_file(first_path, "分析 2026 年 8 月", dedup_strategy="order_id"),
            query_data_file(second_path, "分析 2026 年 8 月", dedup_strategy="order_id"),
        ]
        summary = build_cross_file_summary(analyses)

        self.assertEqual(summary["totals"]["order_count"], 2)
        self.assertEqual(summary["totals"]["sales_amount"], 150.0)
        self.assertEqual(summary["deduplication"]["cross_file_removed_orders"], 1)

    def test_store_order_dedup_keeps_same_order_in_different_stores(self) -> None:
        first_path = self.base_path / "store-a.csv"
        second_path = self.base_path / "store-b.csv"
        pd.DataFrame([{"订单号": "X001", "下单时间": "2026-08-01", "实付金额": 100, "商品名称": "键盘", "店铺名称": "A店"}]).to_csv(first_path, index=False, encoding="utf-8-sig")
        pd.DataFrame([{"订单号": "X001", "下单时间": "2026-08-01", "实付金额": 80, "商品名称": "键盘", "店铺名称": "B店"}]).to_csv(second_path, index=False, encoding="utf-8-sig")

        summary = build_cross_file_summary([
            query_data_file(first_path, "分析", dedup_strategy="store_order_id"),
            query_data_file(second_path, "分析", dedup_strategy="store_order_id"),
        ])

        self.assertEqual(summary["totals"]["order_count"], 2)
        self.assertEqual(summary["totals"]["sales_amount"], 180.0)
        self.assertEqual(summary["deduplication"]["cross_file_removed_orders"], 0)

    def test_custom_anomaly_thresholds_and_history_trend(self) -> None:
        self.assertEqual(detect_analysis_anomalies({"refund_rate": 0.15}, thresholds={"refund_warning": 0.2}), [])
        alerts = detect_analysis_anomalies({"refund_rate": 0.15}, thresholds={"refund_warning": 0.1, "refund_critical": 0.12})
        self.assertEqual(alerts[0]["severity"], "critical")
        config = _normalize_analysis_config({"dedup_strategy": "bad", "refund_warning": 0.4, "refund_critical": 0.2, "store_gap_ratio": 2})
        self.assertEqual(config["dedup_strategy"], "exact")
        self.assertEqual(config["refund_critical"], 0.4)
        self.assertEqual(config["store_gap_ratio"], 1.0)
        trend = _history_trend([
            {"id": "1", "created_at": "2026-08-13T10:00:00+08:00", "totals": {"order_count": 2, "sales_amount": 100}},
            {"id": "2", "created_at": "2026-08-14T10:00:00+08:00", "totals": {"order_count": 3, "sales_amount": 160}},
        ])
        self.assertEqual(trend[-1]["sales_amount_change"], 60.0)
        self.assertEqual(trend[-1]["order_count_change"], 1)
if __name__ == "__main__":
    unittest.main()
