"""
trial_controller.py - 試行・ブロック制御

機能:
- 条件列のランダム化と順序制約の適用
- 1 試行の実行(刺激提示 + 入力ポーリング + データロギング)
"""

from __future__ import annotations

import hashlib
import random
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from data_logger import DataLogger, StimulusEvent, TrialMeta
from input import ButtonInputHandler
from m5stack_receiver import M5StackReceiver
from utils import arcmin_to_pixels, info


@dataclass
class TrialSpec:
    """1 試行の指定。"""
    trial_idx: int
    block_idx: int
    phase: str                     # "practice" / "preliminary_1" / "preliminary_2"
    condition: Dict[str, Any]      # {switch_period_ms, disparity_arcmin, four_stroke}
    rng_seed: int


class TrialController:
    """試行・ブロック・条件の流れを制御する。"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.trial_duration_sec = float(config["trial"]["duration_sec"])
        self.inter_trial_rest_sec = float(config["trial"]["inter_trial_rest_sec"])
        self.trials_per_condition = int(config["trial"]["trials_per_condition"])
        self.randomize_order = bool(config["trial"]["randomize_order"])
        self.fourstroke_constraint = bool(
            config["trial"].get("fourstroke_order_constraint", True)
        )

        self.refresh_rate_hz = float(config["display"]["refresh_rate_hz"])
        self.pixels_per_degree = float(config["display"]["pixels_per_degree"])

        bp = config["stimulus"]["bandpass_noise"]
        self.bp_center_cpd = float(bp["center_cpd"])
        self.bp_bandwidth_oct = float(bp["bandwidth_oct"])
        self.image_width_deg = float(bp["image_width_deg"])
        self.image_height_deg = float(bp["image_height_deg"])

    # ------------------------------------------------------------
    # 条件列生成
    # ------------------------------------------------------------

    def generate_trial_sequence(
        self,
        experiment_phase: str,
        subject_id: str,
    ) -> List[TrialSpec]:
        """
        ランダム化された試行列を生成する。

        - 予備実験1: 4 条件 × trials_per_condition = 12 試行
        - 予備実験2: 12 条件 × trials_per_condition = 36 試行
                     かつ、連続試行で同方向の 4 ストロークを避ける(positive/negative)
        - 練習      : config の practice.conditions をそのまま列挙

        rng_seed は被験者 ID と trial_idx から決定的に派生(再現性のため)。
        """
        if experiment_phase == "practice":
            conds = list(self.config["practice"]["conditions"])
            n_per = 1
        elif experiment_phase == "preliminary_1":
            conds = list(self.config["stimulus"]["preliminary_1_conditions"])
            n_per = self.trials_per_condition
        elif experiment_phase == "preliminary_2":
            conds = list(self.config["stimulus"]["preliminary_2_conditions"])
            n_per = self.trials_per_condition
        else:
            raise ValueError(f"未知の phase: {experiment_phase}")

        all_conds = []
        for c in conds:
            for _ in range(n_per):
                all_conds.append(dict(c))

        if self.randomize_order:
            seed = self._subject_seed(subject_id) + hash(experiment_phase) % (2**31)
            rng = random.Random(seed)
            if experiment_phase == "preliminary_2" and self.fourstroke_constraint:
                ordered = self._shuffle_with_fourstroke_constraint(all_conds, rng)
            else:
                rng.shuffle(all_conds)
                ordered = all_conds
        else:
            ordered = all_conds

        # TrialSpec に変換
        block_idx_map = {
            "practice": 0,
            "preliminary_1": 1,
            "preliminary_2": 2,
        }
        block_idx = block_idx_map.get(experiment_phase, -1)

        trials = []
        for i, cond in enumerate(ordered, start=1):
            trial_seed = self._subject_seed(subject_id) + i * 1000 + block_idx * 100000
            trials.append(
                TrialSpec(
                    trial_idx=i,
                    block_idx=block_idx,
                    phase=experiment_phase,
                    condition=cond,
                    rng_seed=trial_seed & 0x7FFFFFFF,
                )
            )
        return trials

    @staticmethod
    def _subject_seed(subject_id: str) -> int:
        """被験者 ID から決定的に整数シードを得る(再現性のため)。"""
        h = hashlib.md5(subject_id.encode("utf-8")).hexdigest()
        return int(h[:8], 16)

    @staticmethod
    def _shuffle_with_fourstroke_constraint(
        conds: List[Dict[str, Any]],
        rng: random.Random,
    ) -> List[Dict[str, Any]]:
        """
        連続試行で同方向の 4 ストロークが提示されないよう順序を構成する。

        positive/positive、negative/negative の連続を回避する
        (none/none の連続は許容)。

        アルゴリズム: 構成的グリーディ(同種反復文字列の最小化問題と類似)
            1. four_stroke 値ごとに条件をグループ化し、各グループ内で
               switch_period × disparity の組をランダム並べ替え
            2. 残り個数が最大のグループから 1 件取り出して配置していく
               (前回置いた値と同じ positive/negative の場合は次点を採用)
            3. これにより、可能であれば必ず制約を満たす並びが得られる
        """
        from collections import defaultdict

        # グループ化
        groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for c in conds:
            groups[c["four_stroke"]].append(c)
        for key in groups:
            rng.shuffle(groups[key])

        result: List[Dict[str, Any]] = []
        prev: Optional[str] = None

        # グループの残量
        counts: Dict[str, int] = {k: len(v) for k, v in groups.items()}

        while sum(counts.values()) > 0:
            # 配置可能な候補(prev と「positive/positive または negative/negative」
            # にならないもの)
            candidates = []
            for k, n in counts.items():
                if n <= 0:
                    continue
                if prev == k and k in ("positive", "negative"):
                    continue
                candidates.append((k, n))

            if not candidates:
                # 詰み(理論上はこのケースに到達しないはず)
                # 仕方なく残ったものを置く
                candidates = [(k, n) for k, n in counts.items() if n > 0]

            # 残り個数が多い方を優先(タイなら乱択)
            max_n = max(n for _, n in candidates)
            top = [k for k, n in candidates if n == max_n]
            chosen = rng.choice(top)

            result.append(groups[chosen].pop())
            counts[chosen] -= 1
            prev = chosen

        return result

    # ------------------------------------------------------------
    # 1 試行の実行
    # ------------------------------------------------------------

    def run_trial(
        self,
        trial: TrialSpec,
        win,
        input_handler: ButtonInputHandler,
        m5_receiver: Optional[M5StackReceiver],
        data_logger: DataLogger,
        time_origin: float,
        get_pc_time: Callable[[], float],
        override_duration_sec: Optional[float] = None,
    ) -> None:
        """1 試行を実行する。"""
        import stimulus  # 遅延 import(PsychoPy 依存を起動時から遅らせる)

        cond = trial.condition
        switch_period_ms = float(cond["switch_period_ms"])
        disparity_arcmin = float(cond["disparity_arcmin"])
        four_stroke = str(cond["four_stroke"])
        duration_sec = override_duration_sec if override_duration_sec is not None else self.trial_duration_sec

        # 試行ごとに異なるノイズを生成
        img_w = int(round(self.image_width_deg * self.pixels_per_degree))
        img_h = int(round(self.image_height_deg * self.pixels_per_degree))
        info(
            f"試行 {trial.trial_idx} ({trial.phase}): "
            f"切替={switch_period_ms}ms, 視差={disparity_arcmin}arcmin, "
            f"4ストローク={four_stroke}, 画像={img_w}x{img_h}, seed={trial.rng_seed}"
        )

        base_noise = stimulus.generate_bandpass_noise(
            width=img_w, height=img_h,
            center_cpd=self.bp_center_cpd,
            bandwidth_oct=self.bp_bandwidth_oct,
            pixels_per_degree=self.pixels_per_degree,
            seed=trial.rng_seed,
        )
        disparity_px = arcmin_to_pixels(disparity_arcmin, self.pixels_per_degree)
        view_1, view_2 = stimulus.generate_view_pair(base_noise, disparity_px)

        # 入力ハンドラに試行 idx を伝える
        input_handler.set_trial_idx(trial.trial_idx)

        # ログコールバック: フレーム情報を data_logger に流す
        def _log_frame(frame_idx: int, flip_time: float, view_idx: int, inverted: bool):
            # flip_time は psychopy_core.getTime() タイムベース → time_origin を引いて相対化
            data_logger.log_stimulus_event(
                StimulusEvent(
                    time_sec=flip_time - time_origin,
                    trial_idx=trial.trial_idx,
                    frame_idx=frame_idx,
                    view_idx=view_idx,
                    contrast_inverted=inverted,
                    switch_period_ms=switch_period_ms,
                    disparity_arcmin=disparity_arcmin,
                    four_stroke=four_stroke,
                )
            )
            # ボタン入力もフレーム同期でポーリング
            input_handler.poll()

        # 試行開始時刻を記録
        start_time = get_pc_time() - time_origin

        # 刺激提示(本体ループ)
        stimulus.present_with_four_stroke(
            view_1=view_1,
            view_2=view_2,
            four_stroke_phase=four_stroke,
            switch_period_ms=switch_period_ms,
            duration_sec=duration_sec,
            refresh_rate_hz=self.refresh_rate_hz,
            win=win,
            log_callback=_log_frame,
        )

        end_time = get_pc_time() - time_origin

        # 試行メタデータを記録
        data_logger.log_trial_meta(
            TrialMeta(
                trial_idx=trial.trial_idx,
                block_idx=trial.block_idx,
                phase=trial.phase,
                condition=dict(trial.condition),
                start_time_sec=float(start_time),
                end_time_sec=float(end_time),
                rng_seed=int(trial.rng_seed),
            )
        )

        # M5Stack バッファのフラッシュ(あれば)
        if m5_receiver is not None:
            samples = m5_receiver.get_buffer()
            m5_receiver.clear_buffer()
            data_logger.log_accel_samples_bulk(samples)

        # ボタンイベントを data_logger にコピー
        events = input_handler.get_events()
        input_handler.clear_events()
        data_logger.log_button_events_bulk(events)

        # 中間保存(クラッシュ対策)
        data_logger.save_incremental()
