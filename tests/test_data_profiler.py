from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from api.data_profiler import (
    detect_business_fields,
    profile_data_file,
    profile_to_agent_text,
    query_data_file,
    query_to_agent_text,
)


class DataProfilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self.temp_dir.name)
        self.rows = pd.DataFrame(
            [
                {"订单号": "A001", "下单时间": "2026-07-03", "实付金额": "100.00", "退款金额": 0, "数量": 1, "订单状态": "已完成", "商品名称": "键盘", "手机号": "13800138000"},
                {"订单号": "A002", "下单时间": "2026-07-18", "实付金额": "200.00", "退款金额": 0, "数量": 2, "订单状态": "已完成", "商品名称": "鼠标", "手机号": "13900139000"},
                {"订单号": "A003", "下单时间": "2026-08-01", "实付金额": "100.00", "退款金额": 100, "数量": 1, "订单状态": "已退款", "商品名称": "键盘", "手机号": "13700137000"},
                {"订单号": "A004", "下单时间": "2026-08-06", "实付金额": "50.00", "退款金额": 0, "数量": 1, "订单状态": "已完成", "商品名称": "鼠标垫", "手机号": "13600136000"},
            ]
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_detects_common_order_fields(self) -> None:
        detected = detect_business_fields(self.rows.columns)
        self.assertEqual(detected["order_id"]["column"], "订单号")
        self.assertEqual(detected["sales_amount"]["column"], "实付金额")
        self.assertEqual(detected["refund_amount"]["column"], "退款金额")

    def test_profiles_csv_business_metrics_and_masks_sensitive_preview(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")
        profile = profile_data_file(path)
        summary = profile["business_summary"]

        self.assertEqual(profile["profiled_rows"], 4)
        self.assertEqual(profile["column_count"], 8)
        self.assertEqual(summary["order_count"], 4)
        self.assertEqual(summary["sales_amount"], 450.0)
        self.assertEqual(summary["average_order_value"], 112.5)
        self.assertEqual(summary["refund_amount"], 100.0)
        self.assertEqual(summary["refund_order_count"], 1)
        self.assertEqual(summary["refund_rate"], 0.25)
        self.assertEqual(summary["quantity"], 5.0)
        self.assertEqual(profile["preview_rows"][0]["手机号"], "138****8000")
        self.assertEqual([item["month"] for item in profile["monthly_trend"]], ["2026-07", "2026-08"])

        agent_text = profile_to_agent_text(profile)
        self.assertIn("结构化数据画像", agent_text)
        self.assertIn('"销售金额": "实付金额"', agent_text)
        self.assertIn('"经营洞察"', agent_text)
        self.assertIn("不要编造", agent_text)
        self.assertNotIn("13800138000", agent_text)

    def test_builds_grounded_monthly_insights_and_marks_partial_period(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")
        profile = profile_data_file(path)
        insight_data = profile["business_insights"]
        comparison = insight_data["comparison"]

        self.assertEqual(comparison["current_month"], "2026-08")
        self.assertEqual(comparison["previous_month"], "2026-07")
        self.assertEqual(comparison["data_cutoff"], "2026-08-06")
        self.assertFalse(comparison["latest_period_complete"])
        self.assertEqual(comparison["sales_amount"]["current"], 150.0)
        self.assertEqual(comparison["sales_amount"]["previous"], 300.0)
        self.assertEqual(comparison["sales_amount"]["change"], -150.0)
        self.assertEqual(comparison["sales_amount"]["change_rate"], -0.5)
        self.assertEqual(comparison["order_count"]["change_rate"], 0.0)
        self.assertEqual(comparison["average_order_value"]["change_rate"], -0.5)
        self.assertEqual(comparison["top_product_concentration"]["product"], "键盘")
        self.assertEqual(comparison["top_product_concentration"]["sales_share"], 0.4444)

        titles = [item["title"] for item in insight_data["insights"]]
        self.assertTrue(any("最新月份数据截至 2026-08-06" in title for title in titles))
        self.assertTrue(any("销售金额较上月下降 50.0%" in title for title in titles))
        self.assertTrue(any("退款率达到 25.0%" in title for title in titles))
        self.assertTrue(all("原因" not in item["detail"] for item in insight_data["insights"]))
        self.assertIn("最新月销售额变化主要来自订单数还是客单价？", insight_data["suggested_questions"])

    def test_queries_refunds_month_and_product_with_grounded_evidence(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")

        refund_result = query_data_file(path, "只看退款订单")
        self.assertEqual(refund_result["matched_rows"], 1)
        self.assertEqual(refund_result["filters"][0]["type"], "refund")
        self.assertEqual(refund_result["filtered_profile"]["business_summary"]["sales_amount"], 100.0)
        self.assertEqual(refund_result["filtered_profile"]["business_summary"]["refund_rate"], 1.0)

        month_result = query_data_file(path, "分析 2026 年 7 月的订单")
        self.assertEqual(month_result["matched_rows"], 2)
        self.assertEqual(month_result["filters"][0]["type"], "month")
        self.assertEqual(month_result["filtered_profile"]["business_summary"]["sales_amount"], 300.0)

        product_result = query_data_file(path, "只分析商品‘键盘’")
        self.assertEqual(product_result["matched_rows"], 2)
        self.assertEqual(product_result["filters"][0]["type"], "product")
        self.assertEqual(product_result["filtered_profile"]["business_summary"]["sales_amount"], 200.0)

        agent_text = query_to_agent_text(month_result)
        self.assertIn("自然语言订单筛选结果", agent_text)
        self.assertIn("2026 年 7 月", agent_text)
        self.assertIn("全量证据", agent_text)
        self.assertIn("不要编造", agent_text)

    def test_queries_multiple_products_for_comparison(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")

        result = query_data_file(path, "键盘和鼠标对比")

        self.assertEqual(result["matched_rows"], 3)
        self.assertEqual(result["filters"][0]["type"], "product")
        self.assertEqual(result["filters"][0]["products"], ["键盘", "鼠标"])
        self.assertEqual(result["filtered_profile"]["business_summary"]["sales_amount"], 400.0)

        groups = result["comparison_groups"]
        self.assertEqual([group["label"] for group in groups], ["键盘", "鼠标"])
        self.assertEqual(groups[0]["business_summary"]["order_count"], 2)
        self.assertEqual(groups[0]["business_summary"]["sales_amount"], 200.0)
        self.assertEqual(groups[0]["business_summary"]["refund_rate"], 0.5)
        self.assertEqual(groups[1]["business_summary"]["order_count"], 1)
        self.assertEqual(groups[1]["business_summary"]["sales_amount"], 200.0)
        self.assertEqual(groups[1]["business_summary"]["refund_rate"], 0.0)
        self.assertEqual(result["analysis_confidence"]["level"], "高")

        agent_text = query_to_agent_text(result)
        self.assertIn("分组对比", agent_text)
        self.assertIn("分析可信度", agent_text)

    def test_decomposes_sales_change_into_orders_and_average_order_value(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")

        result = query_data_file(path, "为什么 8 月销售额下降")
        decomposition = result["sales_change_decomposition"]

        self.assertEqual(result["decomposition_basis"], "全量趋势证据")
        self.assertEqual(decomposition["current_month"], "2026-08")
        self.assertEqual(decomposition["previous_month"], "2026-07")
        self.assertEqual(decomposition["sales_change"], -150.0)
        self.assertEqual(decomposition["order_count_contribution"], 0.0)
        self.assertEqual(decomposition["average_order_value_contribution"], -150.0)
        self.assertEqual(decomposition["reconciled_change"], -150.0)
        self.assertEqual(decomposition["main_driver"], "客单价")
        self.assertEqual(decomposition["confidence"], "中")

    def test_small_filtered_sample_reduces_confidence(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")

        result = query_data_file(path, "只看退款订单")

        self.assertEqual(result["analysis_confidence"]["level"], "中")
        self.assertTrue(any("样本少于 3 行" in reason for reason in result["analysis_confidence"]["reasons"]))
    def test_query_with_no_matching_rows_returns_empty_profile(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")

        result = query_data_file(path, "分析 2025 年 12 月")

        self.assertEqual(result["matched_rows"], 0)
        self.assertEqual(result["filtered_profile"]["business_summary"]["order_count"], 0)
        self.assertEqual(result["filtered_profile"]["monthly_trend"], [])
        self.assertEqual(result["filtered_profile"]["top_products"], [])
        self.assertTrue(any("没有匹配到数据行" in warning for warning in result["warnings"]))
        self.assertIn(
            "筛选后没有匹配数据，不能据此判断经营表现。",
            result["filtered_profile"]["business_insights"]["analysis_notes"],
        )
    def test_query_without_supported_filter_falls_back_to_full_data(self) -> None:
        path = self.base_path / "orders.csv"
        self.rows.to_csv(path, index=False, encoding="utf-8-sig")
        result = query_data_file(path, "帮我看看这份数据")
        self.assertEqual(result["matched_rows"], 4)
        self.assertEqual(result["filters"], [])
        self.assertTrue(any("未识别到可执行的筛选条件" in warning for warning in result["warnings"]))

    def test_profiles_xlsx_first_sheet(self) -> None:
        path = self.base_path / "orders.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            self.rows.to_excel(writer, index=False, sheet_name="订单明细")
        profile = profile_data_file(path)
        self.assertEqual(profile["sheet_name"], "订单明细")
        self.assertEqual(profile["business_summary"]["order_count"], 4)
        self.assertEqual(profile["business_summary"]["sales_amount"], 450.0)


if __name__ == "__main__":
    unittest.main()
