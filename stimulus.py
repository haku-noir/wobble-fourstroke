"""
stimulus.py - 刺激生成・提示モジュール

機能:
- バンドパスノイズの生成(2D FFT ベース)
- 視点画像ペアの生成(視差つき水平シフト)
- WobbleStereo 時分割提示(視点1/視点2 切替)
- 4ストローク重畳提示(コントラスト反転を含む 4 フレーム周期)

PsychoPy 依存部とそれ以外を分離して設計しているので、
PsychoPy なしの環境でもノイズ生成・視点画像生成はテスト可能。
"""

from __future__ import annotations

from typing import Callable, Optional, Tuple

import numpy as np


# =============================================================
# 1. バンドパスノイズ生成
# =============================================================

def generate_bandpass_noise(
    width: int,
    height: int,
    center_cpd: float,
    bandwidth_oct: float,
    pixels_per_degree: float,
    seed: Optional[int] = None,
) -> np.ndarray:
    """
    2D バンドパスノイズ画像を生成する。

    手順:
        1. 白色ガウスノイズを生成
        2. 2D FFT で周波数領域に変換
        3. 周波数領域でガウシアン帯域通過フィルタを適用
            (中心周波数 center_cpd、片側帯域 bandwidth_oct オクターブ)
        4. 逆 FFT で画像領域に戻す
        5. -1 〜 +1 の範囲に正規化

    Parameters
    ----------
    width, height : int
        画像サイズ(ピクセル)
    center_cpd : float
        中心空間周波数 (cycles/degree)
    bandwidth_oct : float
        帯域幅(片側、octave)。中心周波数の 2^bandwidth_oct 倍の点で
        ガウシアン応答が 0.5 になるように sigma を設定。
    pixels_per_degree : float
        1度あたりピクセル数(装置と観察距離から計算)
    seed : int or None
        乱数シード(被験者が刺激を記憶しないよう試行ごとに変える)

    Returns
    -------
    np.ndarray, shape=(height, width), dtype=float32, range [-1, 1]
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"画像サイズが不正: {width}x{height}")
    if center_cpd <= 0:
        raise ValueError(f"中心空間周波数は正でなければならない: {center_cpd}")

    rng = np.random.default_rng(seed)

    # 1. 白色ガウスノイズ
    noise = rng.standard_normal((height, width))

    # 2. 2D FFT(中心化)
    f_noise = np.fft.fftshift(np.fft.fft2(noise))

    # 3a. 周波数グリッド(cycles/pixel 単位、シフト後)
    fy = np.fft.fftshift(np.fft.fftfreq(height))
    fx = np.fft.fftshift(np.fft.fftfreq(width))
    fx_grid, fy_grid = np.meshgrid(fx, fy)
    f_radial = np.sqrt(fx_grid ** 2 + fy_grid ** 2)  # 0 〜 0.5 cycles/pixel

    # 3b. 中心周波数を cycles/pixel に換算
    center_cpix = center_cpd / pixels_per_degree

    # 3c. ガウシアン応答が中心の 2^bandwidth_oct 倍の点で 0.5 となる sigma
    #     exp(-0.5*((f - fc)/sigma)^2) = 0.5
    #     → sigma = (fc*2^bw - fc) / sqrt(2*ln 2)
    #            = fc * (2^bw - 1) / sqrt(2*ln 2)
    sigma_cpix = center_cpix * (2 ** bandwidth_oct - 1) / np.sqrt(2 * np.log(2))
    if sigma_cpix <= 0:
        raise ValueError("計算された sigma が非正。bandwidth_oct を確認。")

    # 3d. 円対称ガウシアンの帯域通過フィルタ(中心は ±center_cpix の輪)
    bandpass = np.exp(-0.5 * ((f_radial - center_cpix) / sigma_cpix) ** 2)

    # 4. 逆 FFT
    f_filtered = np.fft.ifftshift(f_noise * bandpass)
    img = np.real(np.fft.ifft2(f_filtered))

    # 5. -1 〜 +1 に正規化(最大絶対値で正規化)
    max_abs = float(np.max(np.abs(img)))
    if max_abs > 0:
        img = img / max_abs

    return img.astype(np.float32)


# =============================================================
# 2. 視点画像ペア(WobbleStereo の2視点)
# =============================================================

def _shift_horizontal(img: np.ndarray, shift_px: int) -> np.ndarray:
    """
    画像を水平方向に shift_px だけずらす(zero-padding)。

    shift_px > 0: 右にシフト
    shift_px < 0: 左にシフト
    """
    out = np.zeros_like(img)
    if shift_px == 0:
        out[:] = img
    elif shift_px > 0:
        out[:, shift_px:] = img[:, :-shift_px]
    else:
        out[:, :shift_px] = img[:, -shift_px:]
    return out


def generate_view_pair(
    base_noise: np.ndarray,
    disparity_px: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    視点1と視点2の画像ペアを生成する。

    - 視点1: -disparity_px/2 だけ水平シフト(左)
    - 視点2: +disparity_px/2 だけ水平シフト(右)
    - シフトはピクセル単位、不足部分は zero-padding

    Parameters
    ----------
    base_noise : np.ndarray
        基本ノイズ画像 (height, width), 値域 [-1, +1]
    disparity_px : float
        視差量(ピクセル)。視点1と視点2の総視差。
        小数の場合は半分ずつにしてから四捨五入。

    Returns
    -------
    (view_1, view_2) : tuple of np.ndarray
    """
    half = disparity_px / 2.0
    # 半分ずつシフト、整数化(四捨五入)
    shift_1 = -int(round(half))
    shift_2 = +int(round(half))
    view_1 = _shift_horizontal(base_noise, shift_1)
    view_2 = _shift_horizontal(base_noise, shift_2)
    return view_1, view_2


# =============================================================
# 3. PsychoPy 提示関数(WobbleStereo + 4ストローク)
# =============================================================
# 注意: 以下は PsychoPy 環境でのみ動作する。
#       PsychoPy が未インストールの環境ではインポートはできるが
#       実行時にエラーを出すよう設計している。

try:
    import psychopy.visual  # noqa: F401
    import psychopy.core    # noqa: F401
    _PSYCHOPY_AVAILABLE = True
except ImportError:
    _PSYCHOPY_AVAILABLE = False


def _require_psychopy() -> None:
    if not _PSYCHOPY_AVAILABLE:
        raise RuntimeError(
            "PsychoPy がインストールされていません。"
            "刺激提示には PsychoPy が必要です: pip install psychopy"
        )


def _build_image_stim(win, img: np.ndarray, size_norm: Tuple[float, float] = (2.0, 2.0)):
    """
    numpy 配列から PsychoPy の ImageStim を作成する。

    画像は値域 [-1, +1] のグレースケール。
    size_norm はウィンドウ正規化座標で (2.0, 2.0) → 全画面塗りつぶし。
    """
    import psychopy.visual as visual

    return visual.ImageStim(
        win=win,
        image=img,
        size=size_norm,
        units="norm",
        interpolate=False,  # 真の解像度を保つ(補間なし)
    )


def present_wobble_stereo(
    view_1: np.ndarray,
    view_2: np.ndarray,
    switch_period_ms: float,
    duration_sec: float,
    refresh_rate_hz: float,
    win,
    log_callback: Callable[[int, float, int, bool], None],
    abort_check: Optional[Callable[[], bool]] = None,
) -> None:
    """
    視点1と視点2を switch_period_ms ごとに交互に提示する
    (WobbleStereo 単体、4ストロークなし)。

    内部的には present_with_four_stroke の four_stroke_phase="none" と同等。
    """
    present_with_four_stroke(
        view_1=view_1,
        view_2=view_2,
        four_stroke_phase="none",
        switch_period_ms=switch_period_ms,
        duration_sec=duration_sec,
        refresh_rate_hz=refresh_rate_hz,
        win=win,
        log_callback=log_callback,
        abort_check=abort_check,
    )


def present_with_four_stroke(
    view_1: np.ndarray,
    view_2: np.ndarray,
    four_stroke_phase: str,
    switch_period_ms: float,
    duration_sec: float,
    refresh_rate_hz: float,
    win,
    log_callback: Callable[[int, float, int, bool], None],
    abort_check: Optional[Callable[[], bool]] = None,
) -> None:
    """
    4ストローク位相を含めた時分割提示。

    four_stroke_phase:
        "none":     [view_1, view_2] の 2 フレーム周期(WobbleStereo 単体)
        "positive": [view_1, view_2, ¬view_1, ¬view_2] の 4 フレーム周期
        "negative": [view_2, view_1, ¬view_2, ¬view_1] の 4 フレーム周期

    各「フレーム」は実際には frames_per_switch 個のディスプレイフレームに
    対応する(例: 60Hz, 100ms → 6 ディスプレイフレーム)。

    log_callback(frame_idx, flip_time_sec, view_idx, contrast_inverted) を
    各 win.flip() のたびに呼ぶ。

    abort_check が与えられていれば、True を返したら途中で打ち切る。
    """
    _require_psychopy()

    if four_stroke_phase not in ("none", "positive", "negative"):
        raise ValueError(f"未知の four_stroke_phase: {four_stroke_phase}")

    # フレーム数計算(リフレッシュレートの整数倍に丸める)
    frames_per_switch = max(1, int(round(switch_period_ms / 1000.0 * refresh_rate_hz)))
    total_frames = max(1, int(round(duration_sec * refresh_rate_hz)))

    # 4状態の刺激オブジェクト(再利用してフレーム生成のオーバーヘッドを最小化)
    stim_v1 = _build_image_stim(win, view_1)
    stim_v2 = _build_image_stim(win, view_2)
    stim_v1_inv = _build_image_stim(win, -view_1)
    stim_v2_inv = _build_image_stim(win, -view_2)

    # 提示スケジュール: (stim_obj, view_idx, contrast_inverted)
    if four_stroke_phase == "none":
        schedule = [
            (stim_v1, 1, False),
            (stim_v2, 2, False),
        ]
    elif four_stroke_phase == "positive":
        # [v1, v2, ¬v1, ¬v2] 周期
        schedule = [
            (stim_v1, 1, False),
            (stim_v2, 2, False),
            (stim_v1_inv, 1, True),
            (stim_v2_inv, 2, True),
        ]
    else:  # negative
        # [v2, v1, ¬v2, ¬v1] 周期(positive の時間反転)
        schedule = [
            (stim_v2, 2, False),
            (stim_v1, 1, False),
            (stim_v2_inv, 2, True),
            (stim_v1_inv, 1, True),
        ]

    cycle_len_frames = frames_per_switch * len(schedule)

    # 提示ループ
    for frame_idx in range(total_frames):
        if abort_check is not None and abort_check():
            break

        # サイクル内の位置 → どのセグメントか
        cycle_pos = frame_idx % cycle_len_frames
        segment_idx = cycle_pos // frames_per_switch
        stim, view_idx, inverted = schedule[segment_idx]

        stim.draw()
        flip_time = win.flip()
        log_callback(frame_idx, float(flip_time), view_idx, inverted)


# =============================================================
# 4. 一試行分のスケジュール計算(PsychoPy 不要、テスト用)
# =============================================================

def compute_frame_schedule(
    four_stroke_phase: str,
    switch_period_ms: float,
    duration_sec: float,
    refresh_rate_hz: float,
) -> list[Tuple[int, int, bool]]:
    """
    一試行分のフレーム提示スケジュールを (frame_idx, view_idx, inverted) の
    リストとして計算する。PsychoPy 不要。

    刺激ログの予測やオフラインでの検証に使う。
    """
    if four_stroke_phase not in ("none", "positive", "negative"):
        raise ValueError(f"未知の four_stroke_phase: {four_stroke_phase}")

    frames_per_switch = max(1, int(round(switch_period_ms / 1000.0 * refresh_rate_hz)))
    total_frames = max(1, int(round(duration_sec * refresh_rate_hz)))

    if four_stroke_phase == "none":
        schedule = [(1, False), (2, False)]
    elif four_stroke_phase == "positive":
        schedule = [(1, False), (2, False), (1, True), (2, True)]
    else:
        schedule = [(2, False), (1, False), (2, True), (1, True)]

    cycle_len_frames = frames_per_switch * len(schedule)
    out = []
    for frame_idx in range(total_frames):
        cycle_pos = frame_idx % cycle_len_frames
        segment_idx = cycle_pos // frames_per_switch
        view_idx, inverted = schedule[segment_idx]
        out.append((frame_idx, view_idx, inverted))
    return out
