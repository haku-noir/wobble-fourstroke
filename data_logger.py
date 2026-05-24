"""
data_logger.py - データ保存モジュール

実験中のすべてのイベントをタイムスタンプ付きで記録し、
試行終了時または実験終了時に CSV / YAML として保存する。

保存ファイル:
    button_events.csv     : ボタン押下/離上イベント
    accel_data.csv        : 加速度データ(M5Stack)
    stimulus_events.csv   : 刺激提示イベント(フレーム毎)
    metadata.yaml         : 試行メタデータ(全体)
    post_questionnaire.yaml : 事後質問紙
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import yaml

from input import ButtonEvent  # type: ignore
from m5stack_receiver import AccelSample  # type: ignore


@dataclass
class StimulusEvent:
    """単一フレームの刺激提示イベント。"""
    time_sec: float
    trial_idx: int
    frame_idx: int
    view_idx: int             # 1 or 2
    contrast_inverted: bool   # 4ストロークの反転フラグ
    switch_period_ms: float
    disparity_arcmin: float
    four_stroke: str          # "none" / "positive" / "negative"


@dataclass
class TrialMeta:
    """単一試行のメタデータ。"""
    trial_idx: int
    block_idx: int
    phase: str                 # "practice" / "preliminary_1" / "preliminary_2"
    condition: Dict[str, Any]
    start_time_sec: float
    end_time_sec: float
    rng_seed: int


class DataLogger:
    """
    実験データを一元的に蓄積し、最終的にディスクに書き出す。

    すべての時刻は PsychoPy タイムベース(time_origin を 0 とする)に
    統一される。
    """

    def __init__(
        self,
        subject_id: str,
        output_dir: Path,
        config_snapshot: Optional[Dict[str, Any]] = None,
        experimenter: str = "",
    ):
        self.subject_id = subject_id
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.experimenter = experimenter

        self._button_events: List[ButtonEvent] = []
        self._accel_samples: List[AccelSample] = []
        self._stimulus_events: List[StimulusEvent] = []
        self._trial_metas: List[TrialMeta] = []
        self._questionnaire: Dict[str, Any] = {}
        self._config_snapshot: Dict[str, Any] = config_snapshot or {}

        self._start_datetime = datetime.datetime.now()
        self._end_datetime: Optional[datetime.datetime] = None

    # ------------------------------------------------------------
    # 受け取り API
    # ------------------------------------------------------------

    def log_button_event(self, event: ButtonEvent) -> None:
        self._button_events.append(event)

    def log_button_events_bulk(self, events: List[ButtonEvent]) -> None:
        self._button_events.extend(events)

    def log_accel_sample(self, sample: AccelSample) -> None:
        self._accel_samples.append(sample)

    def log_accel_samples_bulk(self, samples: List[AccelSample]) -> None:
        self._accel_samples.extend(samples)

    def log_stimulus_event(self, event: StimulusEvent) -> None:
        self._stimulus_events.append(event)

    def log_trial_meta(self, meta: TrialMeta) -> None:
        self._trial_metas.append(meta)

    def log_questionnaire(self, data: Dict[str, Any]) -> None:
        """事後質問紙の回答を上書きで記録する。"""
        self._questionnaire = dict(data)

    # ------------------------------------------------------------
    # 中間保存(クラッシュ対策)
    # ------------------------------------------------------------

    def save_incremental(self) -> None:
        """
        中間状態を保存する。実験中に試行終了ごとに呼ぶことで、
        途中でクラッシュしてもそこまでのデータは失われない。
        """
        self._write_button_events()
        self._write_accel_data()
        self._write_stimulus_events()
        self._write_metadata()

    # ------------------------------------------------------------
    # 最終保存
    # ------------------------------------------------------------

    def save_all(self) -> None:
        """全データを最終保存する。"""
        self._end_datetime = datetime.datetime.now()
        self._write_button_events()
        self._write_accel_data()
        self._write_stimulus_events()
        self._write_metadata()
        if self._questionnaire:
            self._write_questionnaire()
        # 設定スナップショットも残す
        if self._config_snapshot:
            with open(self.output_dir / "config_snapshot.yaml", "w", encoding="utf-8") as f:
                yaml.safe_dump(self._config_snapshot, f, allow_unicode=True, sort_keys=False)

    # ------------------------------------------------------------
    # CSV 出力
    # ------------------------------------------------------------

    def _write_button_events(self) -> None:
        if not self._button_events:
            return
        df = pd.DataFrame(
            [
                {
                    "time_sec": e.time_sec,
                    "button": e.button,
                    "event_type": e.event_type,
                    "trial_idx": e.trial_idx,
                }
                for e in self._button_events
            ]
        )
        df.to_csv(self.output_dir / "button_events.csv", index=False)

    def _write_accel_data(self) -> None:
        if not self._accel_samples:
            return
        df = pd.DataFrame(
            [
                {"time_sec": s.time_sec, "ax": s.ax, "ay": s.ay, "az": s.az}
                for s in self._accel_samples
            ]
        )
        df.to_csv(self.output_dir / "accel_data.csv", index=False)

    def _write_stimulus_events(self) -> None:
        if not self._stimulus_events:
            return
        df = pd.DataFrame(
            [
                {
                    "time_sec": e.time_sec,
                    "trial_idx": e.trial_idx,
                    "frame_idx": e.frame_idx,
                    "view_idx": e.view_idx,
                    "contrast_inverted": e.contrast_inverted,
                    "switch_period_ms": e.switch_period_ms,
                    "disparity_arcmin": e.disparity_arcmin,
                    "four_stroke": e.four_stroke,
                }
                for e in self._stimulus_events
            ]
        )
        df.to_csv(self.output_dir / "stimulus_events.csv", index=False)

    def _write_metadata(self) -> None:
        end_dt = self._end_datetime or datetime.datetime.now()
        meta = {
            "subject_id": self.subject_id,
            "experiment_date": self._start_datetime.strftime("%Y-%m-%d"),
            "start_time": self._start_datetime.strftime("%H:%M:%S"),
            "end_time": end_dt.strftime("%H:%M:%S"),
            "config_version": self._config_snapshot.get("experiment", {}).get("version", "unknown"),
            "experimenter": self.experimenter,
            "trials": [
                {
                    "trial_idx": t.trial_idx,
                    "block_idx": t.block_idx,
                    "phase": t.phase,
                    "condition": t.condition,
                    "start_time_sec": t.start_time_sec,
                    "end_time_sec": t.end_time_sec,
                    "rng_seed": t.rng_seed,
                }
                for t in self._trial_metas
            ],
        }
        with open(self.output_dir / "metadata.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump(meta, f, allow_unicode=True, sort_keys=False)

    def _write_questionnaire(self) -> None:
        data = dict(self._questionnaire)
        data["subject_id"] = self.subject_id
        with open(self.output_dir / "post_questionnaire.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)

    # ------------------------------------------------------------
    # 統計情報(コンソール表示用)
    # ------------------------------------------------------------

    def summary(self) -> str:
        return (
            f"被験者 {self.subject_id}: "
            f"ボタンイベント {len(self._button_events)} 件, "
            f"加速度サンプル {len(self._accel_samples)} 件, "
            f"刺激フレーム {len(self._stimulus_events)} 件, "
            f"試行 {len(self._trial_metas)} 件"
        )
