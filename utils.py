"""
utils.py - ユーティリティ関数

設定ファイル読み込み、出力ディレクトリ作成、
共通の計算ヘルパなど。
"""

import os
import sys
import yaml
import datetime
from pathlib import Path
from typing import Any


# =============================================================
# 設定ファイル
# =============================================================

def load_config(config_path: str = "config.yaml") -> dict:
    """YAML 設定ファイルを読み込んで辞書として返す。"""
    config_path = Path(config_path)
    if not config_path.is_file():
        raise FileNotFoundError(
            f"設定ファイルが見つかりません: {config_path.resolve()}"
        )
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    return config


def save_yaml(data: Any, path: str) -> None:
    """データを YAML として保存する。"""
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


# =============================================================
# 出力ディレクトリ
# =============================================================

def create_output_dir(subject_id: str, base_dir: str) -> Path:
    """
    被験者ごとの出力ディレクトリを作成する。

    形式: <base_dir>/<subject_id>_<YYYYMMDD-HHMMSS>/
    """
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dir_name = f"{subject_id}_{timestamp}"
    out_dir = Path(base_dir) / dir_name
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


# =============================================================
# 単位変換
# =============================================================

def arcmin_to_pixels(arcmin: float, pixels_per_degree: float) -> float:
    """視差量 arcmin をピクセル数に変換する。"""
    return arcmin / 60.0 * pixels_per_degree


def degrees_to_pixels(degrees: float, pixels_per_degree: float) -> int:
    """視野角 deg をピクセル数(整数)に変換する。"""
    return int(round(degrees * pixels_per_degree))


def ms_to_frames(ms: float, refresh_rate_hz: float) -> int:
    """
    時間 (ms) をフレーム数に換算する(四捨五入で整数化)。

    リフレッシュレートとずれない正確な提示のため、
    時間ベースではなくフレームベースで制御する。
    """
    return int(round(ms / 1000.0 * refresh_rate_hz))


# =============================================================
# ロギング(コンソール出力)
# =============================================================

def info(msg: str) -> None:
    """実験者向けの情報メッセージをコンソールに出力する。"""
    print(f"[INFO] {msg}", flush=True)


def warn(msg: str) -> None:
    """警告メッセージをコンソールに出力する。"""
    print(f"[WARN] {msg}", file=sys.stderr, flush=True)


def error(msg: str) -> None:
    """エラーメッセージをコンソールに出力する。"""
    print(f"[ERROR] {msg}", file=sys.stderr, flush=True)
