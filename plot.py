"""
plot.py - 解析結果の可視化

生成される図:
  1. interpretation_distribution.png : 条件別 A/B/C/D 確率の棒グラフ
  2. holding_time_hist.png           : ボタン別 holding time ヒストグラム
  3. accel_timeseries.png            : 条件別の加速度時系列
  4. effect_size_function.png        : 刺激パラメータ × 効果量関数
  5. accel_by_interpretation.png     : 解釈別の加速度パターン
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # ヘッドレス環境対応
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import yaml


# 日本語フォント設定(環境依存。利用可能なものを順に試す)
for fontname in ("Noto Sans CJK JP", "Yu Gothic", "Hiragino Sans", "IPAexGothic", "DejaVu Sans"):
    try:
        matplotlib.rcParams["font.family"] = fontname
        break
    except Exception:
        continue
matplotlib.rcParams["axes.unicode_minus"] = False


# ============================================================
# 1. 解釈分布(条件別 A/B/C/D)
# ============================================================

def plot_interpretation_distribution(
    interp_df: pd.DataFrame,
    output_path: Path,
) -> None:
    if interp_df.empty:
        return

    # phase 別にサブプロット
    phases = interp_df["phase"].unique()
    fig, axes = plt.subplots(
        1, len(phases), figsize=(7 * len(phases), 5), squeeze=False,
    )

    for ax_idx, phase in enumerate(phases):
        sub = interp_df[interp_df["phase"] == phase].copy()
        sub["cond_label"] = sub.apply(
            lambda r: f"sw{int(r['switch_period_ms'])}/d{int(r['disparity_arcmin'])}/{r['four_stroke']}",
            axis=1,
        )
        # 列ピボット: 行 = condition, 列 = button
        pivot = sub.pivot_table(
            index="cond_label", columns="button", values="fraction",
            aggfunc="first", fill_value=0.0,
        )
        # ボタンの順序を A, B, C, D に統一
        for btn in ["A", "B", "C", "D"]:
            if btn not in pivot.columns:
                pivot[btn] = 0.0
        pivot = pivot[["A", "B", "C", "D"]]

        ax = axes[0, ax_idx]
        pivot.plot(
            kind="bar", stacked=True, ax=ax,
            color=["#888888", "#3366cc", "#cc3333", "#cccc33"],
        )
        ax.set_title(f"{phase}: 解釈の割合(条件別)")
        ax.set_xlabel("条件")
        ax.set_ylabel("試行時間に対する割合")
        ax.set_ylim(0, 1.0)
        ax.legend(title="ボタン", loc="upper right")
        ax.tick_params(axis="x", rotation=45)
        for label in ax.get_xticklabels():
            label.set_horizontalalignment("right")

    fig.tight_layout()
    fig.savefig(output_path, dpi=120, bbox_inches="tight")
    plt.close(fig)


# ============================================================
# 2. holding time ヒストグラム
# ============================================================

def plot_holding_time_histogram(
    ht_df: pd.DataFrame,
    output_path: Path,
) -> None:
    if ht_df.empty:
        return

    fig, ax = plt.subplots(1, 1, figsize=(8, 5))
    for btn, color in [("A", "#888888"), ("B", "#3366cc"),
                       ("C", "#cc3333"), ("D", "#cccc33")]:
        sub = ht_df[ht_df["button"] == btn]
        if sub.empty:
            continue
        ax.hist(sub["hold_sec"], bins=30, alpha=0.5,
                label=f"{btn} (n={len(sub)})", color=color)
    ax.set_xlabel("Holding time (秒)")
    ax.set_ylabel("頻度")
    ax.set_title("ボタン別 Holding time 分布")
    ax.legend()
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=120)
    plt.close(fig)


# ============================================================
# 3. 加速度時系列(条件別、各試行の中間 30 秒を表示)
# ============================================================

def plot_accel_timeseries_by_condition(
    accel_df: pd.DataFrame,
    trial_metas: list,
    output_path: Path,
    n_per_cond: int = 3,
    display_window_sec: float = 30.0,
) -> None:
    if accel_df.empty or not trial_metas:
        return

    # 試行を条件ごとにグループ化
    cond_groups = {}
    for tm in trial_metas:
        key = (
            tm["condition"]["switch_period_ms"],
            tm["condition"]["disparity_arcmin"],
            tm["condition"]["four_stroke"],
        )
        cond_groups.setdefault(key, []).append(tm)

    n_conds = len(cond_groups)
    fig, axes = plt.subplots(n_conds, 1, figsize=(12, 2.5 * n_conds), squeeze=False)

    for row_idx, (key, metas) in enumerate(sorted(cond_groups.items())):
        ax = axes[row_idx, 0]
        for tm in metas[:n_per_cond]:
            t_mid = 0.5 * (tm["start_time_sec"] + tm["end_time_sec"])
            t_lo = t_mid - display_window_sec / 2
            t_hi = t_mid + display_window_sec / 2
            seg = accel_df[(accel_df["time_sec"] >= t_lo)
                           & (accel_df["time_sec"] <= t_hi)]
            if seg.empty:
                continue
            t_rel = seg["time_sec"].values - tm["start_time_sec"]
            ax.plot(t_rel, seg["ax"].values - np.mean(seg["ax"].values),
                    label=f"trial{tm['trial_idx']} ax", alpha=0.6, linewidth=0.6)
            ax.plot(t_rel, seg["ay"].values - np.mean(seg["ay"].values),
                    label=f"trial{tm['trial_idx']} ay", alpha=0.6, linewidth=0.6)
        ax.set_title(f"sw={key[0]}ms d={key[1]}arcmin fs={key[2]}")
        ax.set_xlabel("試行内時刻 (秒)")
        ax.set_ylabel("加速度 (demean)")
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=7, loc="upper right", ncol=2)

    fig.tight_layout()
    fig.savefig(output_path, dpi=110, bbox_inches="tight")
    plt.close(fig)


# ============================================================
# 4. 効果量関数(刺激パラメータ × 応答強度)
# ============================================================

def plot_effect_size_function(
    eff_df: pd.DataFrame,
    output_path: Path,
) -> None:
    if eff_df.empty:
        return

    phases = eff_df["phase"].unique()
    metrics = ["vibration_rate", "directional_rate", "bias_B_minus_C", "other_rate"]
    metric_titles = ["A (振動)", "B+C (方向性合計)", "B-C (方向性偏り)", "D (その他)"]

    fig, axes = plt.subplots(
        len(phases), len(metrics),
        figsize=(4 * len(metrics), 3.5 * len(phases)),
        squeeze=False,
    )

    for row_idx, phase in enumerate(phases):
        sub = eff_df[eff_df["phase"] == phase].copy()
        for col_idx, (metric, title) in enumerate(zip(metrics, metric_titles)):
            ax = axes[row_idx, col_idx]
            # ヒートマップ: x=switch_period, y=disparity, value=metric
            # four_stroke 別に行を増やしたい → 一旦 mean
            for fs_val, marker in zip(["none", "positive", "negative"],
                                       ["o", "s", "^"]):
                sub_fs = sub[sub["four_stroke"] == fs_val]
                if sub_fs.empty:
                    continue
                ax.scatter(
                    sub_fs["switch_period_ms"],
                    sub_fs[metric],
                    label=f"{fs_val}",
                    marker=marker,
                    s=70,
                    alpha=0.8,
                )
            ax.set_xlabel("switch_period_ms")
            ax.set_ylabel(metric)
            ax.set_title(f"{phase}: {title}")
            ax.grid(True, alpha=0.3)
            ax.legend(fontsize=8)
            if metric == "bias_B_minus_C":
                ax.axhline(0, color="black", linewidth=0.7, alpha=0.5)

    fig.tight_layout()
    fig.savefig(output_path, dpi=120, bbox_inches="tight")
    plt.close(fig)


# ============================================================
# 5. 解釈別の加速度パターン
# ============================================================

def plot_accel_by_interpretation(
    accel_by_interp_df: pd.DataFrame,
    output_path: Path,
) -> None:
    if accel_by_interp_df.empty:
        return

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))

    # 左: ボタン別の振動 RMS
    melted = accel_by_interp_df.melt(
        id_vars=["button"],
        value_vars=["ax_vibration_rms", "ay_vibration_rms", "az_vibration_rms"],
        var_name="axis", value_name="rms",
    )
    sns.boxplot(data=melted, x="button", y="rms", hue="axis",
                order=["A", "B", "C", "D"], ax=axes[0])
    axes[0].set_title("解釈別 振動成分 RMS (0.5-5Hz BPF)")
    axes[0].set_xlabel("ボタン(解釈)")
    axes[0].set_ylabel("RMS")
    axes[0].grid(True, alpha=0.3)

    # 右: ボタン別の平均偏り
    melted2 = accel_by_interp_df.melt(
        id_vars=["button"],
        value_vars=["ax_mean_demean", "ay_mean_demean", "az_mean_demean"],
        var_name="axis", value_name="mean_demean",
    )
    sns.boxplot(data=melted2, x="button", y="mean_demean", hue="axis",
                order=["A", "B", "C", "D"], ax=axes[1])
    axes[1].set_title("解釈別 平均偏り(押下区間内)")
    axes[1].set_xlabel("ボタン(解釈)")
    axes[1].set_ylabel("平均偏り")
    axes[1].axhline(0, color="black", linewidth=0.7, alpha=0.5)
    axes[1].grid(True, alpha=0.3)

    fig.tight_layout()
    fig.savefig(output_path, dpi=120, bbox_inches="tight")
    plt.close(fig)


# ============================================================
# メイン
# ============================================================

def plot_subject(analysis_dir: Path, output_dir: Path,
                 raw_data_dir: Path) -> None:
    """1 被験者の解析結果を可視化する。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"可視化開始: {analysis_dir}")

    # 解析済 CSV を読み込み
    def load_csv(name):
        p = analysis_dir / name
        return pd.read_csv(p) if p.exists() else pd.DataFrame()

    interp = load_csv("interpretation_distribution.csv")
    ht = load_csv("holding_time_distribution.csv")
    accel = load_csv("accel_features.csv")
    eff = load_csv("effect_size_function.csv")
    accel_by_interp = load_csv("accel_by_interpretation.csv")

    # raw からの読み込み
    accel_raw = pd.read_csv(raw_data_dir / "accel_data.csv") \
        if (raw_data_dir / "accel_data.csv").exists() else pd.DataFrame()
    with open(raw_data_dir / "metadata.yaml", "r", encoding="utf-8") as f:
        metadata = yaml.safe_load(f)
    trial_metas = metadata["trials"]

    if not interp.empty:
        plot_interpretation_distribution(
            interp, output_dir / "interpretation_distribution.png"
        )
        print("  → interpretation_distribution.png")

    if not ht.empty:
        plot_holding_time_histogram(
            ht, output_dir / "holding_time_hist.png"
        )
        print("  → holding_time_hist.png")

    if not accel_raw.empty:
        plot_accel_timeseries_by_condition(
            accel_raw, trial_metas, output_dir / "accel_timeseries.png"
        )
        print("  → accel_timeseries.png")

    if not eff.empty:
        plot_effect_size_function(
            eff, output_dir / "effect_size_function.png"
        )
        print("  → effect_size_function.png")

    if not accel_by_interp.empty:
        plot_accel_by_interpretation(
            accel_by_interp, output_dir / "accel_by_interpretation.png"
        )
        print("  → accel_by_interpretation.png")

    print("可視化完了。")


def main() -> int:
    parser = argparse.ArgumentParser(description="可視化")
    parser.add_argument("--subject_id", required=True)
    parser.add_argument("--analysis_base", default="./output")
    parser.add_argument("--raw_data_dir", required=True,
                        help="raw データのディレクトリ(metadata.yaml がある所)")
    args = parser.parse_args()

    plot_subject(
        analysis_dir=Path(args.analysis_base) / args.subject_id,
        output_dir=Path(args.analysis_base) / args.subject_id / "figures",
        raw_data_dir=Path(args.raw_data_dir),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
