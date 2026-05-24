"""
test_stimulus.py - 刺激生成・提示の動作確認

実行内容:
  1. バンドパスノイズの生成と簡易表示
  2. 視点ペアの生成と差分の可視化
  3. PsychoPy ウィンドウで時分割提示の確認(WobbleStereo 単体)
  4. PsychoPy ウィンドウで 4 ストロークの確認(positive / negative)

PsychoPy なしでも 1, 2 は実行可能(画像はファイル出力)。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

from stimulus import (
    generate_bandpass_noise,
    generate_view_pair,
    compute_frame_schedule,
)
from utils import arcmin_to_pixels, load_config


def test_noise_and_views(config: dict, save_dir: Path) -> None:
    """ノイズと視点ペアを生成し、PNG として保存する。"""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib 無し → 画像保存はスキップ")
        return

    bp = config["stimulus"]["bandpass_noise"]
    pix_per_deg = float(config["display"]["pixels_per_degree"])

    # 表示用に縮小サイズで生成(高速確認)
    w, h = 512, 512
    noise = generate_bandpass_noise(
        width=w, height=h,
        center_cpd=bp["center_cpd"],
        bandwidth_oct=bp["bandwidth_oct"],
        pixels_per_degree=pix_per_deg,
        seed=42,
    )
    # 視差20arcmin
    disparity_arcmin = 20.0
    disparity_px = arcmin_to_pixels(disparity_arcmin, pix_per_deg)
    v1, v2 = generate_view_pair(noise, disparity_px)

    fig, axes = plt.subplots(2, 2, figsize=(8, 8))
    axes[0, 0].imshow(noise, cmap="gray", vmin=-1, vmax=1)
    axes[0, 0].set_title(f"バンドパスノイズ ({bp['center_cpd']}cpd, BW={bp['bandwidth_oct']}oct)")
    axes[0, 1].imshow(v2 - v1, cmap="RdBu", vmin=-1, vmax=1)
    axes[0, 1].set_title(f"v2 - v1 (差分、視差={disparity_arcmin}arcmin)")
    axes[1, 0].imshow(v1, cmap="gray", vmin=-1, vmax=1)
    axes[1, 0].set_title("view_1 (-disparity/2)")
    axes[1, 1].imshow(v2, cmap="gray", vmin=-1, vmax=1)
    axes[1, 1].set_title("view_2 (+disparity/2)")
    for ax in axes.ravel():
        ax.axis("off")
    fig.tight_layout()
    out_path = save_dir / "test_stimulus_noise.png"
    fig.savefig(out_path, dpi=100)
    plt.close(fig)
    print(f"画像保存: {out_path}")

    # 周波数スペクトルもプロット
    fig, ax = plt.subplots(1, 1, figsize=(6, 6))
    spectrum = np.abs(np.fft.fftshift(np.fft.fft2(noise)))
    ax.imshow(np.log10(spectrum + 1), cmap="viridis")
    ax.set_title("ノイズの周波数スペクトル(log10)")
    out_path = save_dir / "test_stimulus_spectrum.png"
    fig.savefig(out_path, dpi=100)
    plt.close(fig)
    print(f"画像保存: {out_path}")


def test_schedule(config: dict) -> None:
    """フレームスケジュールの構造を確認する。"""
    refresh = float(config["display"]["refresh_rate_hz"])
    print(f"\n=== フレームスケジュール検証 ({refresh}Hz) ===")
    for phase in ["none", "positive", "negative"]:
        for sw in [100, 200]:
            sched = compute_frame_schedule(phase, sw, 1.0, refresh)
            views = [s[1] for s in sched]
            invs = [s[2] for s in sched]
            n_v1 = sum(1 for v in views if v == 1)
            n_inv = sum(1 for i in invs if i)
            print(f"  {phase:9s} sw={sw}ms: {len(sched)}フレーム, "
                  f"view1={n_v1}, view2={len(sched)-n_v1}, inverted={n_inv}")


def test_psychopy_presentation(config: dict) -> None:
    """PsychoPy で短時間提示し、見え方を確認する。"""
    try:
        from psychopy import visual, core, event, monitors  # type: ignore
        import stimulus  # PsychoPy 経由の関数を使うため再 import
    except ImportError:
        print("PsychoPy 無し → 提示テストはスキップ")
        return

    print("\n=== PsychoPy 提示テスト(短時間)===")
    print("各条件 5 秒提示。スペースキーで早送り、Esc で中止。")
    print("見え方として、振動(双方向)/方向性が知覚されるかを確認してください。")

    bp = config["stimulus"]["bandpass_noise"]
    pix_per_deg = float(config["display"]["pixels_per_degree"])
    refresh = float(config["display"]["refresh_rate_hz"])

    # ウィンドウ
    mon = monitors.Monitor("test_monitor")
    mon.setWidth(60)
    mon.setSizePix([1280, 720])
    win = visual.Window(
        size=[1280, 720], fullscr=False, screen=0,
        units="norm", color=(0, 0, 0), monitor=mon,
        allowGUI=False, waitBlanking=True,
    )

    # 画像生成(画面サイズ控えめ)
    img_w = 1024
    img_h = int(round(1024 * 720 / 1280))
    noise = stimulus.generate_bandpass_noise(
        width=img_w, height=img_h,
        center_cpd=bp["center_cpd"],
        bandwidth_oct=bp["bandwidth_oct"],
        pixels_per_degree=pix_per_deg,
        seed=42,
    )

    abort_flag = {"abort": False}
    def abort_check():
        keys = event.getKeys(keyList=["escape", "space"])
        if "escape" in keys:
            abort_flag["abort"] = True
            return True
        if "space" in keys:
            return True
        return False

    try:
        for sw, dis_amin, fs in [
            (100, 10, "none"),
            (200, 20, "none"),
            (100, 20, "positive"),
            (100, 20, "negative"),
        ]:
            if abort_flag["abort"]:
                break
            disparity_px = arcmin_to_pixels(dis_amin, pix_per_deg)
            v1, v2 = stimulus.generate_view_pair(noise, disparity_px)
            print(f"  提示: sw={sw}ms, 視差={dis_amin}arcmin, fs={fs}")

            # ラベル表示
            label = visual.TextStim(
                win, text=f"sw={sw}ms d={dis_amin}arcmin fs={fs}",
                pos=(0, 0.9), height=0.05, color="white",
            )
            label.draw()
            win.flip()
            core.wait(0.5)

            stimulus.present_with_four_stroke(
                view_1=v1, view_2=v2,
                four_stroke_phase=fs,
                switch_period_ms=sw,
                duration_sec=5.0,
                refresh_rate_hz=refresh,
                win=win,
                log_callback=lambda *args: None,
                abort_check=abort_check,
            )
    finally:
        win.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="刺激の動作確認")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--save_dir", default="./test_output")
    parser.add_argument("--no_psychopy", action="store_true", help="PsychoPy 提示テストをスキップ")
    args = parser.parse_args()

    config = load_config(args.config)
    save_dir = Path(args.save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)

    test_noise_and_views(config, save_dir)
    test_schedule(config)
    if not args.no_psychopy:
        test_psychopy_presentation(config)

    print("\n完了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
