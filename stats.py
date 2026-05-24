"""
stats.py - 統計検定

被験者数が予備実験段階で 5-10 名と少ないため、有意性検定中心ではなく
効果量推定 + ベイズ的アプローチを併用する設計とする。

実装する解析:
  1. 条件比較: 各解釈の確率に対する混合効果モデル(切片+条件固定効果、被験者ランダム効果)
  2. 4ストローク × 方向性運動解釈の分割表(全被験者プール)
  3. 加速度の方向偏りと 4 ストローク位相の相関(全被験者プール)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

try:
    import statsmodels.api as sm
    from statsmodels.formula.api import mixedlm
    _SM_AVAILABLE = True
except ImportError:
    _SM_AVAILABLE = False


# ============================================================
# 複数被験者のデータを読み込んで結合
# ============================================================

def load_all_subjects(analysis_base: Path, subject_ids: List[str]) -> Dict[str, pd.DataFrame]:
    """analyze.py の出力を複数被験者分まとめて読み込む。"""
    frames = {
        "interpretation_distribution": [],
        "accel_features": [],
        "accel_by_interpretation": [],
        "effect_size_function": [],
    }
    for sid in subject_ids:
        sdir = analysis_base / sid
        if not sdir.is_dir():
            print(f"[WARN] {sid} のディレクトリが見つかりません: {sdir}")
            continue
        for name in list(frames.keys()):
            p = sdir / f"{name}.csv"
            if p.exists():
                df = pd.read_csv(p)
                df["subject_id"] = sid
                frames[name].append(df)

    return {
        k: (pd.concat(v, ignore_index=True) if v else pd.DataFrame())
        for k, v in frames.items()
    }


# ============================================================
# 1. 混合効果モデル: 解釈確率の条件依存性
# ============================================================

def mixed_model_interpretation(interp_df: pd.DataFrame) -> Dict[str, Any]:
    """
    fraction ~ switch_period_ms + disparity_arcmin + four_stroke + (1|subject_id)
    を各 button (A/B/C/D) 別に推定する。

    戻り値: button -> {fixed_effects, conf_int, p_values, n}
    """
    if not _SM_AVAILABLE:
        return {"error": "statsmodels が利用できません"}
    if interp_df.empty:
        return {}

    results = {}
    for btn in ["A", "B", "C", "D"]:
        sub = interp_df[interp_df["button"] == btn].copy()
        if sub.empty or sub["subject_id"].nunique() < 2:
            results[btn] = {"error": "データ不足(被験者 2 以上必要)"}
            continue
        # カテゴリ列を文字列化
        sub["four_stroke"] = sub["four_stroke"].astype(str)
        try:
            model = mixedlm(
                "fraction ~ switch_period_ms + disparity_arcmin + C(four_stroke)",
                data=sub,
                groups=sub["subject_id"],
            )
            fit = model.fit(reml=False, method="lbfgs", disp=False)
            results[btn] = {
                "n_obs": int(len(sub)),
                "n_subjects": int(sub["subject_id"].nunique()),
                "fixed_effects": {k: float(v) for k, v in fit.params.items()},
                "p_values": {k: float(v) for k, v in fit.pvalues.items()},
                "conf_int": {
                    k: [float(low), float(high)]
                    for k, (low, high) in fit.conf_int().iterrows()
                },
                "aic": float(fit.aic) if hasattr(fit, "aic") else None,
            }
        except Exception as e:
            results[btn] = {"error": f"モデル収束失敗: {e}"}
    return results


# ============================================================
# 2. 4ストローク × 方向性解釈の分割表
# ============================================================

def fourstroke_direction_contingency(interp_df: pd.DataFrame) -> Dict[str, Any]:
    """
    4 ストローク位相と方向性解釈(B 優位 / C 優位 / 中立)の関連を分割表で集計。

    各 (subject × condition) で B/C のどちらが優位かを判定し、
    four_stroke と直交させて集計する。
    """
    if interp_df.empty:
        return {}

    # 各行 = (subject_id, condition, button)
    # 同じ condition で B/C の fraction を比較するため pivot
    pivot = interp_df.pivot_table(
        index=["subject_id", "phase", "switch_period_ms",
               "disparity_arcmin", "four_stroke"],
        columns="button",
        values="fraction",
        aggfunc="first",
        fill_value=0.0,
    ).reset_index()
    for btn in ["A", "B", "C", "D"]:
        if btn not in pivot.columns:
            pivot[btn] = 0.0

    # 優位判定(差 >= 0.05 を有意とみなす簡易判定)
    def label_direction(r):
        diff = r["B"] - r["C"]
        if diff > 0.05:
            return "B>"
        if diff < -0.05:
            return "C>"
        return "neutral"

    pivot["direction_label"] = pivot.apply(label_direction, axis=1)

    # 分割表
    table = pd.crosstab(pivot["four_stroke"], pivot["direction_label"])
    # 検定(chi-square)
    chi2_result = None
    if _SM_AVAILABLE and table.shape[0] >= 2 and table.shape[1] >= 2:
        try:
            from scipy.stats import chi2_contingency
            chi2, p, dof, expected = chi2_contingency(table.values)
            chi2_result = {
                "chi2": float(chi2),
                "p_value": float(p),
                "dof": int(dof),
            }
        except Exception as e:
            chi2_result = {"error": str(e)}

    return {
        "contingency_table": table.to_dict(),
        "chi_square_test": chi2_result,
        "n_observations": int(len(pivot)),
    }


# ============================================================
# 3. 加速度方向偏り × 4 ストローク位相の相関
# ============================================================

def accel_fourstroke_correlation(accel_feats_df: pd.DataFrame) -> Dict[str, Any]:
    """
    試行レベルで、加速度の低周波偏り(ax/ay/az_lowfreq_mean)が
    4 ストローク位相と関連するかを推定する。

    各軸について、four_stroke の各レベル(none/positive/negative)で
    lowfreq_mean の分布の中央値と IQR を出力。
    """
    if accel_feats_df.empty:
        return {}

    results = {}
    for axis in ("ax", "ay", "az"):
        col = f"{axis}_lowfreq_mean"
        if col not in accel_feats_df.columns:
            continue
        per_fs = {}
        for fs_val in ["none", "positive", "negative"]:
            sub = accel_feats_df[accel_feats_df["four_stroke"] == fs_val]
            if sub.empty:
                continue
            vals = sub[col].dropna().values
            if len(vals) == 0:
                continue
            per_fs[fs_val] = {
                "n": int(len(vals)),
                "median": float(np.median(vals)),
                "iqr": [float(np.percentile(vals, 25)),
                        float(np.percentile(vals, 75))],
                "mean": float(np.mean(vals)),
                "sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0,
            }
        results[axis] = per_fs

        # 簡易: positive と negative の中央値差(効果量の代用)
        if "positive" in per_fs and "negative" in per_fs:
            results[axis]["pos_minus_neg_median"] = (
                per_fs["positive"]["median"] - per_fs["negative"]["median"]
            )

    return results


# ============================================================
# メイン
# ============================================================

def run_stats(analysis_base: Path, output_path: Path, subject_ids: List[str]) -> None:
    print(f"統計解析: 被験者 {subject_ids}")
    data = load_all_subjects(analysis_base, subject_ids)
    print(f"  interp: {len(data['interpretation_distribution'])} 行")
    print(f"  accel_feats: {len(data['accel_features'])} 行")

    report = {
        "subject_ids": subject_ids,
        "n_subjects": len(subject_ids),
        "interpretation_mixed_model": mixed_model_interpretation(
            data["interpretation_distribution"]
        ),
        "fourstroke_direction_contingency": fourstroke_direction_contingency(
            data["interpretation_distribution"]
        ),
        "accel_fourstroke_correlation": accel_fourstroke_correlation(
            data["accel_features"]
        ),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)
    print(f"レポート保存: {output_path}")
    print("注意: 被験者数 5-10 名の予備実験では、p 値ではなく効果量と")
    print("      信頼区間を中心に解釈してください。")


def main() -> int:
    parser = argparse.ArgumentParser(description="統計解析")
    parser.add_argument("--subjects", nargs="+", required=True,
                        help="被験者 ID リスト(例: S001 S002 S003)")
    parser.add_argument("--analysis_base", default="./output")
    parser.add_argument("--output", default="./output/stats_report.json")
    args = parser.parse_args()

    run_stats(
        analysis_base=Path(args.analysis_base),
        output_path=Path(args.output),
        subject_ids=args.subjects,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
