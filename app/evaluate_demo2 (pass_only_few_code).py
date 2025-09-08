# app/evaluation/demo2_output_evaluator.py

import json
import pandas as pd
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional
import logging
from datetime import datetime
import re
import argparse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Match Pinecone export headers
MASTER_NAME_COL = "external_product_name"   # product description
MASTER_CODE_COL = "internal_product_id"     # correct internal code


class Demo2OutputEvaluator:
    """
    Evaluates Demo2 JSON output files for accuracy using Hit@1, Hit@10, and MRR.

    Modes:
      A) Ground-truth CSV (legacy):
         - CSV with columns: external_product_name, expected_item_code
      B) Master DB CSV (preferred):
         - CSV with columns: external_product_name, internal_product_id
    """

    def __init__(self, output_dir: str = "evaluation_results"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.results: List[Dict] = []

    # -------- I/O --------

    def load_demo2_output(self, json_file_path: str) -> List[Dict]:
        with open(json_file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        logger.info(f"Loaded Demo2 output with {len(data)} converted products")
        return data

    def load_ground_truth(self, ground_truth_path: str) -> pd.DataFrame:
        df = pd.read_csv(ground_truth_path)
        required_cols = ['external_product_name', 'expected_item_code']
        for col in required_cols:
            if col not in df.columns:
                raise ValueError(f"Ground truth missing required column: {col}")
        logger.info(f"Loaded ground truth with {len(df)} entries")
        return df

    def load_master_db(self, master_db_path: str) -> pd.DataFrame:
        df = pd.read_csv(master_db_path)
        if MASTER_NAME_COL not in df.columns or MASTER_CODE_COL not in df.columns:
            raise ValueError(
                f"Master DB must have columns '{MASTER_NAME_COL}' and '{MASTER_CODE_COL}'. "
                f"Found: {list(df.columns)}"
            )
        # Normalize text for matching
        df["_norm_name"] = df[MASTER_NAME_COL].astype(str).map(self._norm_text)
        df["_raw_name"] = df[MASTER_NAME_COL].astype(str)
        df["_raw_code"] = df[MASTER_CODE_COL].astype(str)
        logger.info(f"Loaded master DB with {len(df)} items")
        return df

    # -------- Normalization helpers --------

    def _norm_text(self, s: str) -> str:
        if s is None:
            return ""
        t = str(s)
        t = re.sub(r"\s+", "", t)  # remove whitespace
        t = t.upper()
        return t

    def _norm_code(self, s: str) -> str:
        if s is None:
            return ""
        return re.sub(r"\s+", "", str(s)).upper()

    # -------- Resolution of expected code (Master DB mode) --------

    def _resolve_expected_code_from_master(
        self, external_name: str, master_df: pd.DataFrame
    ) -> Optional[str]:
        if not external_name:
            return None

        raw = external_name.strip()
        norm = self._norm_text(raw)

        # 1) Exact match
        exact = master_df[master_df["_raw_name"] == raw]
        if not exact.empty:
            return exact.iloc[0]["_raw_code"]

        # 2) Normalized match
        ne = master_df[master_df["_norm_name"] == norm]
        if not ne.empty:
            return ne.iloc[0]["_raw_code"]

        # 3) Contains-based
        for _, row in master_df.iterrows():
            mn = row["_raw_name"]
            if raw in mn or mn in raw:
                return row["_raw_code"]

        return None

    # -------- Evaluation core --------

    def extract_external_name(self, mixed_field: str) -> str:
        if '|' in mixed_field:
            return mixed_field.split('|')[0].strip()
        return mixed_field.strip()

    def _find_expected_code(
        self,
        external_name: str,
        ground_truth_df: Optional[pd.DataFrame],
        master_df: Optional[pd.DataFrame]
    ) -> Optional[str]:
        if ground_truth_df is not None:
            exact = ground_truth_df[ground_truth_df['external_product_name'] == external_name]
            if not exact.empty:
                return exact.iloc[0]['expected_item_code']
            for _, row in ground_truth_df.iterrows():
                a, b = external_name, row['external_product_name']
                if a in b or b in a:
                    logger.warning(f"Fuzzy match: '{external_name}' -> '{b}'")
                    return row['expected_item_code']
            return None

        if master_df is not None:
            return self._resolve_expected_code_from_master(external_name, master_df)

        return None

    def evaluate_single_conversion(
        self,
        conversion_result: Dict,
        ground_truth_df: Optional[pd.DataFrame],
        master_df: Optional[pd.DataFrame]
    ) -> Dict:
        try:
            pre_convert = conversion_result.get('pre-convert', {})
            converted = conversion_result.get('converted', {})

            external_name = self.extract_external_name(pre_convert.get('mixed', ''))
            candidates = converted.get('candidates', [])

            expected_code = self._find_expected_code(external_name, ground_truth_df, master_df)

            if expected_code is None:
                return {
                    'external_name': external_name,
                    'expected_code': None,
                    'found': False,
                    'rank': None,
                    'hit_at_1': False,
                    'hit_at_10': False,
                    'reciprocal_rank': 0.0,
                    'error': 'No expected code resolved',
                    'num_candidates': len(candidates)
                }

            norm_expected = self._norm_code(expected_code)

            rank, found, hit_at_1 = None, False, False
            for i, candidate in enumerate(candidates, 1):
                candidate_code = candidate.get('product-code', candidate.get('product_code', ''))
                if self._norm_code(candidate_code) == norm_expected:
                    rank = i
                    found = True
                    hit_at_1 = (i == 1)
                    break

            hit_at_10 = bool(found and rank is not None and rank <= 10)
            reciprocal_rank = 1.0 / rank if found and rank else 0.0

            return {
                'external_name': external_name,
                'expected_code': expected_code,
                'found': found,
                'rank': rank,
                'hit_at_1': hit_at_1,
                'hit_at_10': hit_at_10,
                'reciprocal_rank': reciprocal_rank,
                'error': None,
                'num_candidates': len(candidates),
                'top_3_candidates': [
                    {
                        'rank': i+1,
                        'code': c.get('product-code', c.get('product_code', '')),
                        'name': c.get('product-name', c.get('product_name', '')),
                        'score': c.get('score', 0.0)
                    }
                    for i, c in enumerate(candidates[:3])
                ]
            }

        except Exception as e:
            return {
                'external_name': 'ERROR',
                'expected_code': None,
                'found': False,
                'rank': None,
                'hit_at_1': False,
                'hit_at_10': False,
                'reciprocal_rank': 0.0,
                'error': str(e),
                'num_candidates': 0
            }

    # -------- Evaluate Demo2 output (now inside the class) --------
    def evaluate_demo2_output(
        self,
        demo2_json_path: str,
        ground_truth_path: Optional[str] = None,
        master_db_path: Optional[str] = None
    ) -> Dict:
        if not ground_truth_path and not master_db_path:
            raise ValueError("Provide either --ground_truth or --master_db")

        demo2_output = self.load_demo2_output(demo2_json_path)
        ground_truth_df = self.load_ground_truth(ground_truth_path) if ground_truth_path else None
        master_df = self.load_master_db(master_db_path) if master_db_path else None

        self.results = []
        logger.info(f"Starting evaluation of {len(demo2_output)} conversions...")

        for i, conversion in enumerate(demo2_output):
            logger.info(f"Evaluating {i+1}/{len(demo2_output)}")
            result = self.evaluate_single_conversion(conversion, ground_truth_df, master_df)
            result['conversion_id'] = i
            self.results.append(result)

        metrics = self.calculate_overall_metrics()
        summary = self.generate_analysis_summary()

        return {
            'evaluation_info': {
                'demo2_output_file': demo2_json_path,
                'ground_truth_file': ground_truth_path or '',
                'master_db_file': master_db_path or '',
                'evaluation_timestamp': datetime.now().isoformat(),
                'total_conversions': len(demo2_output),
                'mode': 'master_db' if master_db_path else 'ground_truth'
            },
            'metrics': metrics,
            'analysis_summary': summary,
            'detailed_results': self.results
        }

    # -------- Aggregation & reporting --------

    def calculate_overall_metrics(self) -> Dict:
        if not self.results:
            return {'hit_at_1': 0.0, 'hit_at_10': 0.0, 'mrr': 0.0, 'total_evaluated': 0}

        valid = [r for r in self.results if r['expected_code'] is not None]

        if not valid:
            logger.warning("No valid results found (no expected codes resolved)")
            return {
                'hit_at_1': 0.0,
                'hit_at_10': 0.0,
                'mrr': 0.0,
                'total_evaluated': len(self.results),
                'valid_evaluations': 0,
                'missing_expected': len(self.results)
            }

        hit1 = sum(1 for r in valid if r.get('hit_at_1')) / len(valid)
        hit10 = sum(1 for r in valid if r.get('hit_at_10')) / len(valid)
        mrr = float(np.mean([r['reciprocal_rank'] for r in valid]))

        return {
            'hit_at_1': round(hit1, 4),
            'hit_at_10': round(hit10, 4),
            'mrr': round(mrr, 4),
            'total_evaluated': len(self.results),
            'valid_evaluations': len(valid),
            'successful_cases_hit10': int(round(hit10 * len(valid))),
            'failed_cases_hit10': len(valid) - int(round(hit10 * len(valid))),
            'missing_expected': len(self.results) - len(valid)
        }

    def generate_analysis_summary(self) -> Dict:
        if not self.results:
            return {}
        valid = [r for r in self.results if r['expected_code'] is not None]
        successes = [r for r in valid if r['hit_at_10']]
        failures = [r for r in valid if not r['hit_at_10']]

        rank_distribution = {}
        for r in successes:
            rk = r['rank']
            rank_distribution[f'rank_{rk}'] = rank_distribution.get(f'rank_{rk}', 0) + 1

        candidate_counts = [r['num_candidates'] for r in self.results]

        failure_reasons = {
            'not_found_in_candidates': len([f for f in failures if not f['found']]),
            'rank_beyond_10': len([f for f in failures if f['found'] and (f['rank'] or 999) > 10]),
            'processing_errors': len([r for r in self.results if r['error']])
        }

        return {
            'success_rank_distribution': rank_distribution,
            'failure_breakdown': failure_reasons,
            'average_success_rank': round(np.mean([r['rank'] for r in successes]), 2) if successes else 0,
            'candidate_statistics': {
                'min_candidates': min(candidate_counts) if candidate_counts else 0,
                'max_candidates': max(candidate_counts) if candidate_counts else 0,
                'avg_candidates': round(np.mean(candidate_counts), 2) if candidate_counts else 0
            }
        }

    def save_evaluation_results(self, results: Dict, output_name: str = None) -> str:
        if output_name is None:
            output_name = f"demo2_evaluation_{self.timestamp}.json"
        output_path = self.output_dir / output_name
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        logger.info(f"Evaluation results saved to: {output_path}")
        return str(output_path)

    def save_failure_analysis(self, results: Dict, output_name: str = None) -> str:
        if output_name is None:
            output_name = f"demo2_failures_{self.timestamp}.csv"

        failures = [r for r in results['detailed_results']
                    if not r['hit_at_10'] and r['expected_code'] is not None]

        if not failures:
            logger.info("No failures to save")
            return ""

        rows = []
        for failure in failures:
            top = failure.get('top_3_candidates', [])
            row = {
                'external_name': failure['external_name'],
                'expected_code': failure['expected_code'],
                'found_in_results': failure['found'],
                'actual_rank': failure['rank'],
                'num_candidates': failure['num_candidates'],
                'error': failure['error'] or ''
            }
            for i in range(3):
                if i < len(top):
                    row[f'top{i+1}_code'] = top[i]['code']
                    row[f'top{i+1}_name'] = top[i]['name']
                    row[f'top{i+1}_score'] = top[i]['score']
                else:
                    row[f'top{i+1}_code'] = ''
                    row[f'top{i+1}_name'] = ''
                    row[f'top{i+1}_score'] = 0
            rows.append(row)

        df = pd.DataFrame(rows)
        output_path = self.output_dir / output_name
        df.to_csv(output_path, index=False, encoding='utf-8')
        logger.info(f"Failure analysis saved to: {output_path}")
        return str(output_path)

    def print_evaluation_summary(self, results: Dict):
        print("\n" + "="*60)
        print("DEMO2 OUTPUT EVALUATION RESULTS")
        print("="*60)

        metrics = results['metrics']
        summary = results['analysis_summary']
        info = results['evaluation_info']

        print(f"Input file: {info['demo2_output_file']}")
        if info['mode'] == 'ground_truth':
            print(f"Ground truth: {info['ground_truth_file']}")
        else:
            print(f"Master DB: {info['master_db_file']}")
        print(f"Evaluation time: {info['evaluation_timestamp']}")
        print(f"Total conversions: {info['total_conversions']}")
        print(f"Mode: {info['mode']}")

        print("\n" + "-"*40)
        print("OVERALL METRICS")
        print("-"*40)
        print(f"Hit@1:  {metrics.get('hit_at_1', 0.0):.3f}")
        print(f"Hit@10: {metrics.get('hit_at_10', 0.0):.3f} "
              f"({metrics.get('successful_cases_hit10', 0)}/{metrics.get('valid_evaluations', 0)})")
        print(f"MRR:    {metrics.get('mrr', 0.0):.3f}")
        print(f"Valid evaluations: {metrics.get('valid_evaluations', 0)}")
        print(f"Missing expected code: {metrics.get('missing_expected', 0)}")

        print("\n" + "-"*40)
        print("SUCCESS ANALYSIS")
        print("-"*40)
        if summary.get('success_rank_distribution'):
            for rank, count in sorted(summary['success_rank_distribution'].items()):
                rank_num = rank.replace('rank_', '')
                print(f"Rank {rank_num}: {count} cases")
        print(f"Average success rank: {summary.get('average_success_rank', 0)}")

        print("\n" + "-"*40)
        print("FAILURE ANALYSIS")
        print("-"*40)
        failure_breakdown = summary.get('failure_breakdown', {})
        print(f"Not found in candidates: {failure_breakdown.get('not_found_in_candidates', 0)}")
        print(f"Rank beyond 10: {failure_breakdown.get('rank_beyond_10', 0)}")
        print(f"Processing errors: {failure_breakdown.get('processing_errors', 0)}")

        print("\n" + "-"*40)
        print("CANDIDATE STATISTICS")
        print("-"*40)
        cs = summary.get('candidate_statistics', {})
        print(f"Min candidates per conversion: {cs.get('min_candidates', 0)}")
        print(f"Max candidates per conversion: {cs.get('max_candidates', 0)}")
        print(f"Avg candidates per conversion: {cs.get('avg_candidates', 0)}")


def main():
    parser = argparse.ArgumentParser(description="Evaluate Demo2 JSON output accuracy")
    parser.add_argument("--demo2_output", required=True, help="Path to Demo2 JSON output file")
    parser.add_argument("--ground_truth", help="Legacy CSV with external_product_name, expected_item_code")
    parser.add_argument("--master_db", help="Preferred Master DB CSV with external_product_name, internal_product_id")
    parser.add_argument("--output_dir", default="evaluation_results", help="Directory to save results")
    args = parser.parse_args()

    evaluator = Demo2OutputEvaluator(args.output_dir)

    try:
        results = evaluator.evaluate_demo2_output(
            demo2_json_path=args.demo2_output,
            ground_truth_path=args.ground_truth,
            master_db_path=args.master_db
        )
        evaluator.save_evaluation_results(results)
        evaluator.save_failure_analysis(results)
        evaluator.print_evaluation_summary(results)

    except Exception as e:
        logger.error(f"Evaluation failed: {e}")
        return 1

    return 0


if __name__ == "__main__":
    main()
