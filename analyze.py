"""
analyze.py - 基本解析

機能:
  1. ボタンイベントから三解釈の確率分布、holding time 分布を計算
  2. 加速度データを姿勢角(roll/pitch)に変換
  3. 加速度の振動成分(BPF + スペクトル解析)を抽出
  4. 加速度の低周波成分(0.1 Hz 以下)を抽出
  5. ボタンイベントと加速度の時間同期解析(解釈別の加速度パターン)
  6. 刺激パラメータの関数としての効果量関数を推定

出力ディレクトリ: analysis/<subject_id>/
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yaml
from scipy import signal


# ============================================================
# データ読み込み
# ============================================================

def load_subject_data(data_dir: Path) -> Dict[str, Any]:
    """1 被験者分のデータを読み込む。"""
    out = {}
    out["button_events"] = pd.read_csv(data_dir / "button_events.csv") \
        if (data_dir / "button_events.csv").exists() else pd.DataFrame()
    out["accel_data"] = pd.read_csv(data_dir / "accel_data.csv") \
        if (data_dir / "accel_data.csv").exists() else pd.DataFrame()
    out["stimulus_events"] = pd.read_csv(data_dir / "stimulus_events.csv") \
        if (data_dir / "stimulus_events.csv").exists() else pd.DataFrame()
    with open(data_dir / "metadata.yaml", "r", encoding="utf-8") as f:
        out["metadata"] = yaml.safe_load(f)
    return out


def find_latest_subject_dir(base_dir: Path, subject_id: str) -> Path:
    """同一被験者の最新ディレクトリを探す。"""
    candidates = sorted(base_dir.glob(f"{subject_id}_*"))
    if not candidates:
        raise FileNotFoundError(
            f"{subject_id} のデータが見つかりません: {base_dir}"
        )
    return candidates[-1]


# ============================================================
# 1. 三解釈分布 + holding time
# ============================================================

def compute_holding_times(
    button_events: pd.DataFrame,
    trial_metas: List[Dict[str, Any]],
) -> pd.DataFrame:
    """
    各押下区間の長さ(holding time)を計算する。

    返り値の DataFrame: trial_idx, button, start_sec, end_sec, hold_sec
    """
    if button_events.empty:
        return pd.DataFrame(columns=["trial_idx", "button", "start_sec", "end_sec", "hold_sec"])

    rows = []
    # trial_idx ごとに処理
    for trial_idx, group in button_events.groupby("trial_idx"):
        # 試行終了時刻(release が欠けている場合の補完用)
        trial_end = None
        for tm in trial_metas:
            if tm["trial_idx"] == trial_idx:
                trial_end = tm["end_time_sec"]
                break

        # press と release を時系列でペアリング(button 別)
        for btn, g in group.sort_values("time_sec").groupby("button"):
            press_time: Optional[float] = None
            for _, row in g.iterrows():
                if row["event_type"] == "press":
                    if press_time is not None:
                        # 連続 press: 直前の押下を捨て、新しい press から再開
                        pass
                    press_time = float(row["time_sec"])
                elif row["event_type"] == "release":
                    if press_time is None:
                        continue  # release のみは無視
                    rows.append({
                        "trial_idx": trial_idx,
                        "button": btn,
                        "start_sec": press_time,
                        "end_sec": float(row["time_sec"]),
                        "hold_sec": float(row["time_sec"]) - press_time,
                    })
                    press_time = None
            # release されないまま試行が終わった場合
            if press_time is not None and trial_end is not None:
                rows.append({
                    "trial_idx": trial_idx,
                    "button": btn,
                    "start_sec": press_time,
                    "end_sec": trial_end,
                    "hold_sec": trial_end - press_time,
                })

    return pd.DataFrame(rows)


def compute_interpretation_distribution(
    holding_times: pd.DataFrame,
    trial_metas: List[Dict[str, Any]],
    trial_duration_sec: float,
) -> pd.DataFrame:
    """
    条件別に、各解釈(A/B/C/D)の累積押下時間と割合を計算する。
    """
    meta_df = pd.DataFrame(trial_metas)
    if meta_df.empty:
        return pd.DataFrame()

    # 条件を分解
    def cond_key(row):
        c = row["condition"]
        return (c["switch_period_ms"], c["disparity_arcmin"], c["four_stroke"], row["phase"])

    meta_df["cond_key"] = meta_df.apply(cond_key, axis=1)
    holding_times = holding_times.merge(
        meta_df[["trial_idx", "cond_key"]],
        on="trial_idx",
        how="left",
    )

    # 各 cond × button の合計 hold 秒数
    agg = holding_times.groupby(["cond_key", "button"])["hold_sec"].sum().reset_index()

    # 試行数で割って 1 試行あたり平均、さらに duration で割って割合
    n_per_cond = meta_df.groupby("cond_key").size().rename("n_trials").reset_index()
    agg = agg.merge(n_per_cond, on="cond_key")
    agg["mean_hold_per_trial"] = agg["hold_sec"] / agg["n_trials"]
    agg["fraction"] = agg["mean_hold_per_trial"] / trial_duration_sec

    # 条件をデコード
    agg[["switch_period_ms", "disparity_arcmin", "four_stroke", "phase"]] = pd.DataFrame(
        agg["cond_key"].tolist(), index=agg.index
    )
    return agg.drop(columns=["cond_key"])


# ============================================================
# 2. 加速度 → 姿勢角
# ============================================================

def accel_to_tilt(
    accel_df: pd.DataFrame,
    g_value: float = 9.80665,
) -> pd.DataFrame:
    """
    加速度三軸 → roll/pitch(姿勢角、ラジアン)に変換。

    accel が m/s^2 単位の場合は g_value=9.80665、
    G 単位の場合は g_value=1.0 を渡す。

    定義:
      roll  = atan2(ay, az)         (左右の傾き)
      pitch = atan2(-ax, sqrt(ay^2 + az^2))   (前後の傾き)
    """
    if accel_df.empty:
        return pd.DataFrame(columns=["time_sec", "roll_rad", "pitch_rad"])
    ax = accel_df["ax"].values / g_value
    ay = accel_df["ay"].values / g_value
    az = accel_df["az"].values / g_value
    roll = np.arctan2(ay, az)
    pitch = np.arctan2(-ax, np.sqrt(ay ** 2 + az ** 2))
    return pd.DataFrame({
        "time_sec": accel_df["time_sec"].values,
        "roll_rad": roll,
        "pitch_rad": pitch,
    })


# ============================================================
# 3. 加速度の振動成分(バンドパス)
# ============================================================

def bandpass_filter(
    x: np.ndarray,
    fs: float,
    low_hz: float,
    high_hz: float,
    order: int = 4,
) -> np.ndarray:
    """4次バターワース帯域通過フィルタ。"""
    nyq = 0.5 * fs
    low = low_hz / nyq
    high = min(high_hz / nyq, 0.999)
    if low >= high:
        return np.zeros_like(x)
    b, a = signal.butter(order, [low, high], btype="band")
    return signal.filtfilt(b, a, x)


def compute_accel_features_per_trial(
    accel_df: pd.DataFrame,
    trial_metas: List[Dict[str, Any]],
    fs: float = 100.0,
) -> pd.DataFrame:
    """
    試行ごとに加速度の特徴量を計算する。

    特徴量:
      - 振動成分 (0.5-5 Hz BPF) の RMS / 各軸
      - 低周波成分 (< 0.1 Hz LPF) の平均偏り / 各軸
      - 主スペクトルピーク周波数 (0.1-10 Hz)
    """
    if accel_df.empty:
        return pd.DataFrame()

    rows = []
    for tm in trial_metas:
        t_start = tm["start_time_sec"]
        t_end = tm["end_time_sec"]
        seg = accel_df[(accel_df["time_sec"] >= t_start) & (accel_df["time_sec"] <= t_end)]
        if len(seg) < int(fs):
            continue  # 1 秒未満は捨てる

        feats = {
            "trial_idx": tm["trial_idx"],
            "phase": tm["phase"],
            "switch_period_ms": tm["condition"]["switch_period_ms"],
            "disparity_arcmin": tm["condition"]["disparity_arcmin"],
            "four_stroke": tm["condition"]["four_stroke"],
        }
        for axis in ("ax", "ay", "az"):
            x = seg[axis].values.astype(float)
            x_demean = x - np.mean(x)

            # 振動成分 RMS
            x_bp = bandpass_filter(x_demean, fs, 0.5, 5.0)
            feats[f"{axis}_vibration_rms"] = float(np.sqrt(np.mean(x_bp ** 2)))

            # 低周波(0.1Hz 以下)→ 平均ドリフト/偏り
            # LPF
            try:
                b, a = signal.butter(2, 0.1 / (0.5 * fs), btype="low")
                x_lp = signal.filtfilt(b, a, x_demean)
                feats[f"{axis}_lowfreq_mean"] = float(np.mean(x_lp))
                feats[f"{axis}_lowfreq_range"] = float(np.max(x_lp) - np.min(x_lp))
            except Exception:
                feats[f"{axis}_lowfreq_mean"] = float("nan")
                feats[f"{axis}_lowfreq_range"] = float("nan")

            # スペクトルピーク
            try:
                f, Pxx = signal.welch(x_demean, fs=fs, nperseg=min(512, len(x_demean)))
                mask = (f >= 0.1) & (f <= 10.0)
                if mask.any():
                    feats[f"{axis}_peak_freq_hz"] = float(f[mask][np.argmax(Pxx[mask])])
                else:
                    feats[f"{axis}_peak_freq_hz"] = float("nan")
            except Exception:
                feats[f"{axis}_peak_freq_hz"] = float("nan")

        rows.append(feats)

    return pd.DataFrame(rows)


# ============================================================
# 4. 解釈 × 加速度の時間同期解析
# ============================================================

def compute_accel_by_interpretation(
    accel_df: pd.DataFrame,
    holding_times: pd.DataFrame,
    fs: float = 100.0,
) -> pd.DataFrame:
    """
    押下区間ごとに、その区間内の加速度の RMS と低周波平均を計算する。

    返り値: trial_idx, button, start_sec, end_sec, ax/ay/az の vibration_rms, lowfreq_mean
    """
    if accel_df.empty or holding_times.empty:
        return pd.DataFrame()

    rows = []
    for _, h in holding_times.iterrows():
        seg = accel_df[
            (accel_df["time_sec"] >= h["start_sec"])
            & (accel_df["time_sec"] <= h["end_sec"])
        ]
        if len(seg) < int(fs * 0.5):  # 0.5 秒未満は捨てる
            continue
        feats = {
            "trial_idx": int(h["trial_idx"]),
            "button": h["button"],
            "start_sec": h["start_sec"],
            "end_sec": h["end_sec"],
            "hold_sec": h["hold_sec"],
        }
        for axis in ("ax", "ay", "az"):
            x = seg[axis].values.astype(float)
            x_demean = x - np.mean(x)
            x_bp = bandpass_filter(x_demean, fs, 0.5, 5.0)
            feats[f"{axis}_vibration_rms"] = float(np.sqrt(np.mean(x_bp ** 2)))
            feats[f"{axis}_mean_demean"] = float(np.mean(x_demean))
        rows.append(feats)
    return pd.DataFrame(rows)


# ============================================================
# 5. 効果量関数(刺激パラメータ × 応答強度)
# ============================================================

def compute_effect_size_function(
    interp_dist: pd.DataFrame,
) -> pd.DataFrame:
    """
    刺激パラメータごとの解釈確率の効果量(B-C 差、A 率など)を計算する。
    """
    if interp_dist.empty:
        return pd.DataFrame()

    # pivot: 行=condition, 列=button → fraction
    pivot = interp_dist.pivot_table(
        index=["phase", "switch_period_ms", "disparity_arcmin", "four_stroke"],
        columns="button",
        values="fraction",
        aggfunc="first",
        fill_value=0.0,
    ).reset_index()

    # 必要な列を確保
    for btn in ["A", "B", "C", "D"]:
        if btn not in pivot.columns:
            pivot[btn] = 0.0

    pivot["bias_B_minus_C"] = pivot["B"] - pivot["C"]      # 方向性偏り(整流効果の指標)
    pivot["vibration_rate"] = pivot["A"]                    # 振動率
    pivot["directional_rate"] = pivot["B"] + pivot["C"]     # 方向性合計
    pivot["other_rate"] = pivot["D"]
    return pivot


# ============================================================
# メイン
# ============================================================

def analyze_subject(data_dir: Path, output_dir: Path,
                    trial_duration_sec: float = 60.0,
                    accel_fs_hz: float = 100.0,
                    accel_unit_g: bool = True) -> None:
    """1 被験者分の解析を実行し、CSV を出力する。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"解析開始: {data_dir} → {output_dir}")

    data = load_subject_data(data_dir)
    trial_metas = data["metadata"]["trials"]

    # 1. holding time + 解釈分布
    ht = compute_holding_times(data["button_events"], trial_metas)
    ht.to_csv(output_dir / "holding_time_distribution.csv", index=False)
    print(f"  holding times: {len(ht)} 件")

    interp = compute_interpretation_distribution(ht, trial_metas, trial_duration_sec)
    interp.to_csv(output_dir / "interpretation_distribution.csv", index=False)
    print(f"  解釈分布: {len(interp)} 行")

    # 2. 加速度 → 姿勢角(時系列出力)
    g_value = 1.0 if accel_unit_g else 9.80665
    tilt = accel_to_tilt(data["accel_data"], g_value=g_value)
    if not tilt.empty:
        tilt.to_csv(output_dir / "tilt_timeseries.csv", index=False)
        print(f"  姿勢角時系列: {len(tilt)} サンプル")

    # 3. 加速度特徴量(試行別)
    accel_feats = compute_accel_features_per_trial(
        data["accel_data"], trial_metas, fs=accel_fs_hz,
    )
    if not accel_feats.empty:
        accel_feats.to_csv(output_dir / "accel_features.csv", index=False)
        print(f"  加速度特徴量: {len(accel_feats)} 試行")

    # 4. 解釈別の加速度
    accel_by_interp = compute_accel_by_interpretation(
        data["accel_data"], ht, fs=accel_fs_hz,
    )
    if not accel_by_interp.empty:
        accel_by_interp.to_csv(output_dir / "accel_by_interpretation.csv", index=False)
        print(f"  解釈別加速度: {len(accel_by_interp)} 区間")

    # 5. 効果量関数
    eff = compute_effect_size_function(interp)
    if not eff.empty:
        eff.to_csv(output_dir / "effect_size_function.csv", index=False)
        print(f"  効果量関数: {len(eff)} 条件")

    print("解析完了。")


def main() -> int:
    parser = argparse.ArgumentParser(description="基本解析")
    parser.add_argument("--subject_id", required=True)
    parser.add_argument("--data_base", default="../data")
    parser.add_argument("--output_base", default="./output")
    parser.add_argument("--trial_duration_sec", type=float, default=60.0)
    parser.add_argument("--accel_fs_hz", type=float, default=100.0)
    parser.add_argument("--accel_unit_g", action="store_true", default=True,
                        help="加速度が G 単位の場合(デフォルト)")
    parser.add_argument("--accel_unit_mss", action="store_true",
                        help="加速度が m/s^2 単位の場合")
    args = parser.parse_args()

    data_base = Path(args.data_base)
    subject_dir = find_latest_subject_dir(data_base, args.subject_id)
    output_dir = Path(args.output_base) / args.subject_id

    analyze_subject(
        data_dir=subject_dir,
        output_dir=output_dir,
        trial_duration_sec=args.trial_duration_sec,
        accel_fs_hz=args.accel_fs_hz,
        accel_unit_g=not args.accel_unit_mss,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
