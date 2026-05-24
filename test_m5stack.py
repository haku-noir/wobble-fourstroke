"""
test_m5stack.py - M5Stack 受信動作確認

実行内容:
  1. シリアル接続を確認
  2. 数秒間データを受信し、サンプリングレート・同期精度をチェック
  3. パケットロス、パースエラーをカウント
"""

from __future__ import annotations

import argparse
import sys
import time

import numpy as np

from m5stack_receiver import M5StackReceiver
from utils import load_config


def main() -> int:
    parser = argparse.ArgumentParser(description="M5Stack 動作確認")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--duration_sec", type=float, default=10.0,
                        help="計測時間(秒)")
    args = parser.parse_args()

    config = load_config(args.config)
    m5 = config["m5stack"]
    print(f"接続先: port={m5['port']} baud={m5['baudrate']}")

    # time_origin は test 用にゼロ
    receiver = M5StackReceiver(
        port=m5["port"],
        baudrate=m5["baudrate"],
        sampling_rate_hz=m5["sampling_rate_hz"],
        time_origin=0.0,
        get_psychopy_time=time.perf_counter,
        read_timeout_sec=m5["read_timeout_sec"],
    )

    try:
        receiver.start()
    except Exception as e:
        print(f"[ERROR] シリアル接続失敗: {e}")
        print("  config.yaml の m5stack.port を実機に合わせてください。")
        print("  Linux: ls /dev/ttyUSB* / Mac: ls /dev/cu.usbserial-*")
        return 1

    print(f"{args.duration_sec} 秒間、データを受信します...")
    t0 = time.time()
    while time.time() - t0 < args.duration_sec:
        time.sleep(0.5)
        n = receiver.n_received
        err = receiver.n_parse_errors
        sync = "同期済" if receiver.is_synced() else "未同期"
        print(f"  経過 {time.time()-t0:5.1f}s | サンプル {n:5d} | パース誤り {err:3d} | {sync}")

    receiver.stop()

    samples = receiver.get_buffer()
    print(f"\n=== 結果 ===")
    print(f"受信サンプル総数: {len(samples)}")
    print(f"パースエラー    : {receiver.n_parse_errors}")

    if len(samples) < 10:
        print("[WARN] サンプル数が少なすぎます。接続・スケッチを確認してください。")
        return 1

    times = np.array([s.time_sec for s in samples])
    dt = np.diff(times)
    rate = 1.0 / np.mean(dt) if len(dt) > 0 else 0
    print(f"実測サンプリングレート: {rate:.2f} Hz (設定: {m5['sampling_rate_hz']} Hz)")
    print(f"間隔の中央値          : {np.median(dt)*1000:.2f} ms")
    print(f"間隔の最大値          : {np.max(dt)*1000:.2f} ms")
    print(f"間隔の標準偏差        : {np.std(dt)*1000:.2f} ms")

    accel = np.array([(s.ax, s.ay, s.az) for s in samples])
    print(f"加速度 ax: 平均 {accel[:,0].mean():+.3f}, 範囲 [{accel[:,0].min():+.3f}, {accel[:,0].max():+.3f}]")
    print(f"加速度 ay: 平均 {accel[:,1].mean():+.3f}, 範囲 [{accel[:,1].min():+.3f}, {accel[:,1].max():+.3f}]")
    print(f"加速度 az: 平均 {accel[:,2].mean():+.3f}, 範囲 [{accel[:,2].min():+.3f}, {accel[:,2].max():+.3f}]")
    print("  ※ 静置状態で az ≒ 1.0 G(または 9.8 m/s²)であれば重力を測定できている")

    return 0


if __name__ == "__main__":
    sys.exit(main())
