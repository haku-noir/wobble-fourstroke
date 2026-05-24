"""
main.py - 実験のエントリポイント

実験フロー:
    1. 教示
    2. 練習試行(3 試行)
    3. 予備実験1(12 試行 = 4 条件 × 3 試行)
    4. 中間休憩(15 分)
    5. 予備実験2(36 試行 = 12 条件 × 3 試行)
    6. 事後質問紙

使い方:
    python main.py --subject_id S001
    python main.py --subject_id S001 --no_m5stack       # M5Stack 無しで動作確認
    python main.py --subject_id S001 --skip_practice    # 練習をスキップ
    python main.py --subject_id S001 --phase preliminary_1  # 予備1のみ実施
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

import yaml

from data_logger import DataLogger
from input import ButtonInputHandler
from m5stack_receiver import M5StackReceiver
from trial_controller import TrialController, TrialSpec
from utils import create_output_dir, info, load_config, warn, error


# ------------------------------------------------------------
# PsychoPy ウィンドウ作成
# ------------------------------------------------------------

def setup_window(config: dict):
    """PsychoPy ウィンドウを作成する。"""
    from psychopy import visual, monitors  # 遅延 import

    disp = config["display"]

    # モニタプロファイル
    mon = monitors.Monitor("experiment_monitor")
    mon.setWidth(60)  # 仮(実機に合わせて補正)
    mon.setSizePix([disp["resolution_width"], disp["resolution_height"]])

    win = visual.Window(
        size=[disp["resolution_width"], disp["resolution_height"]],
        fullscr=bool(disp.get("fullscreen", True)),
        screen=0,
        units="norm",
        color=(2.0 * disp.get("background_luminance", 0.5) - 1.0,) * 3,  # [-1,1] 系
        colorSpace="rgb",
        monitor=mon,
        allowGUI=False,
        waitBlanking=True,
    )

    # 実測リフレッシュレートのチェック
    measured = win.getActualFrameRate(nIdentical=20, nMaxFrames=120, threshold=1.0)
    if measured is not None:
        nominal = float(disp["refresh_rate_hz"])
        info(f"実測リフレッシュレート: {measured:.2f} Hz (設定値: {nominal:.2f} Hz)")
        if abs(measured - nominal) > 2.0:
            warn(
                f"実測 ({measured:.2f}) と config の設定値 ({nominal:.2f}) のずれが大きい。"
                f"config.yaml の display.refresh_rate_hz を見直してください。"
            )

    return win


# ------------------------------------------------------------
# 教示・休憩画面
# ------------------------------------------------------------

def show_message(win, text: str, wait_key: str = "space",
                 duration_sec: Optional[float] = None) -> None:
    """テキスト画面を表示し、キー入力 or 時間経過まで待つ。"""
    from psychopy import visual, event, core

    msg = visual.TextStim(
        win=win,
        text=text,
        height=0.05,
        color="white",
        wrapWidth=1.6,
        units="norm",
    )
    msg.draw()
    win.flip()

    if duration_sec is not None:
        # タイマー進行(キーで早送り可)
        clock = core.Clock()
        while clock.getTime() < duration_sec:
            keys = event.getKeys(keyList=[wait_key, "escape"])
            if "escape" in keys:
                raise KeyboardInterrupt("実験者が中止しました")
            if wait_key in keys:
                break
            core.wait(0.05)
    else:
        # キー入力を待つ
        keys = event.waitKeys(keyList=[wait_key, "escape"])
        if "escape" in keys:
            raise KeyboardInterrupt("実験者が中止しました")


def show_instructions(win) -> None:
    text = (
        "── 実験への参加ありがとうございます ──\n\n"
        "これから視覚刺激を提示し、見え方を 4 つのボタンで答えていただきます。\n\n"
        "刺激を見ているあいだ、今もっとも近い「見え方」のボタンを押し続けてください。\n"
        "見え方が変わったら、ボタンを離して新しいボタンを押してください。\n\n"
        "  A : 振動(双方向に揺れる感じ)\n"
        "  B : 方向性 +(一方向に流れる感じ)\n"
        "  C : 方向性 −(B と反対方向)\n"
        "  D : その他(該当なし・判別不能)\n\n"
        "1 試行 60 秒、合計 48 試行(練習を除く)です。\n"
        "途中で休憩を挟みます。\n\n"
        "[Space] で次へ"
    )
    show_message(win, text)


def show_practice_intro(win) -> None:
    text = (
        "── 練習試行 ──\n\n"
        "本実験の前に 3 試行だけ練習します。\n"
        "刺激と回答の感覚に慣れてください。\n\n"
        "[Space] で開始"
    )
    show_message(win, text)


def show_block_intro(win, block_name: str, n_trials: int) -> None:
    text = (
        f"── {block_name} ──\n\n"
        f"これから {n_trials} 試行行います。\n"
        f"試行間に休憩が入ります。\n\n"
        f"[Space] で開始"
    )
    show_message(win, text)


def show_inter_trial_rest(win, duration_sec: float, trial_idx: int, n_total: int) -> None:
    text = (
        f"小休憩({int(duration_sec)} 秒)\n\n"
        f"進捗: {trial_idx} / {n_total}\n\n"
        f"姿勢を整えて、楽にして待ってください。\n"
        f"[Space] でスキップ可"
    )
    show_message(win, text, duration_sec=duration_sec)


def show_break(win, duration_min: float) -> None:
    text = (
        f"── 中間休憩({int(duration_min)} 分)──\n\n"
        f"水分補給など、自由に休んでください。\n"
        f"再開準備ができたら [Space] で次へ進みます。\n\n"
        f"({int(duration_min)} 分経過後も任意のタイミングで再開可)"
    )
    show_message(win, text, duration_sec=duration_min * 60)


# ------------------------------------------------------------
# 事後質問紙
# ------------------------------------------------------------

def run_post_questionnaire(win, data_logger: DataLogger) -> None:
    """
    事後質問紙(簡易版): コンソール入力を主とする。
    後で本格的な GUI に差し替え可能。
    """
    from psychopy import event

    text = (
        "── 事後質問紙 ──\n\n"
        "実験お疲れさまでした。\n"
        "実験全体の印象を実験者にお伝えください。\n"
        "実験者がコンソールで入力します。\n\n"
        "[Space] でこの画面を閉じる"
    )
    show_message(win, text)

    # コンソール入力(実験者が代理入力)
    print("\n=== 事後質問紙(実験者がコンソールで入力)===")
    primary = input("主観報告の中心(例: vibration_with_occasional_direction): ").strip()
    try:
        stereo = int(input("立体感の強さ(1-7 リッカート): ").strip() or "0")
    except ValueError:
        stereo = 0
    bias = input("方向性偏りの全体傾向(例: slight_+_direction / none / strong_-): ").strip()
    print("自由記述(複数行可、空行で終了):")
    free_lines = []
    while True:
        line = input()
        if line == "":
            break
        free_lines.append(line)
    free_text = "\n".join(free_lines)

    data_logger.log_questionnaire({
        "overall_experience": {
            "primary_perception": primary,
            "stereoscopic_impression": stereo,
            "directional_bias_overall": bias,
        },
        "free_text_comments": free_text,
    })


# ------------------------------------------------------------
# 試行ブロックの実行
# ------------------------------------------------------------

def run_trial_block(
    win,
    trials,
    config: dict,
    input_handler: ButtonInputHandler,
    m5_receiver: Optional[M5StackReceiver],
    data_logger: DataLogger,
    trial_controller: TrialController,
    time_origin: float,
    get_pc_time,
    inter_trial_rest_sec: Optional[float] = None,
    override_duration_sec: Optional[float] = None,
) -> None:
    rest_sec = inter_trial_rest_sec
    if rest_sec is None:
        rest_sec = float(config["trial"]["inter_trial_rest_sec"])

    n_total = len(trials)
    for i, trial in enumerate(trials):
        # 試行実行
        trial_controller.run_trial(
            trial=trial,
            win=win,
            input_handler=input_handler,
            m5_receiver=m5_receiver,
            data_logger=data_logger,
            time_origin=time_origin,
            get_pc_time=get_pc_time,
            override_duration_sec=override_duration_sec,
        )

        # 最終試行以外は休憩
        if i < n_total - 1:
            show_inter_trial_rest(win, rest_sec, i + 1, n_total)


# ------------------------------------------------------------
# エントリポイント
# ------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="WobbleStereo + 4ストローク予備実験")
    parser.add_argument("--subject_id", required=True, help="被験者 ID(例: S001)")
    parser.add_argument("--config", default="config.yaml", help="設定ファイル")
    parser.add_argument("--no_m5stack", action="store_true", help="M5Stack 無しで動作")
    parser.add_argument("--skip_practice", action="store_true", help="練習を飛ばす")
    parser.add_argument(
        "--phase",
        choices=["all", "preliminary_1", "preliminary_2"],
        default="all",
        help="実施するフェーズ",
    )
    args = parser.parse_args()

    # 1. 設定読み込み
    config = load_config(args.config)
    if args.no_m5stack:
        config["m5stack"]["enabled"] = False
    config["m5stack"]["enabled"] = False

    # 2. 出力ディレクトリ
    out_dir = create_output_dir(
        subject_id=args.subject_id,
        base_dir=config["experiment"]["output_base_dir"],
    )
    info(f"出力ディレクトリ: {out_dir}")

    # 3. PsychoPy ウィンドウ
    from psychopy import core as psychopy_core  # 遅延 import
    win = setup_window(config)
    time_origin = psychopy_core.getTime()
    get_pc_time = psychopy_core.getTime
    info(f"PsychoPy time_origin = {time_origin:.3f} 秒")

    # 4. モジュール初期化
    data_logger = DataLogger(
        subject_id=args.subject_id,
        output_dir=out_dir,
        config_snapshot=config,
        experimenter=config.get("experimenter", {}).get("name", ""),
    )
    input_handler = ButtonInputHandler(config["button_mapping"])

    m5_receiver: Optional[M5StackReceiver] = None
    if config["m5stack"]["enabled"]:
        try:
            m5_receiver = M5StackReceiver(
                port=config["m5stack"]["port"],
                baudrate=config["m5stack"]["baudrate"],
                sampling_rate_hz=config["m5stack"]["sampling_rate_hz"],
                time_origin=time_origin,
                get_psychopy_time=get_pc_time,
                read_timeout_sec=config["m5stack"]["read_timeout_sec"],
            )
            m5_receiver.start()
            info("M5Stack 受信スレッド開始")
            # 起動同期待ち(数秒)
            t0 = time.time()
            while not m5_receiver.is_synced() and (time.time() - t0) < 5.0:
                time.sleep(0.1)
            if not m5_receiver.is_synced():
                warn("M5Stack 時刻同期がタイムアウト。継続するが時刻精度に注意。")
            else:
                info("M5Stack 時刻同期完了")
        except Exception as e:
            warn(f"M5Stack 初期化失敗: {e}。M5Stack なしで継続。")
            m5_receiver = None

    input_handler.start_recording()
    trial_controller = TrialController(config)

    try:
        # 5. 教示
        show_instructions(win)

        # 6. 練習
        if config["practice"]["enable"] and not args.skip_practice:
            show_practice_intro(win)
            practice_trials = trial_controller.generate_trial_sequence("practice", args.subject_id)
            run_trial_block(
                win=win, trials=practice_trials, config=config,
                input_handler=input_handler, m5_receiver=m5_receiver,
                data_logger=data_logger, trial_controller=trial_controller,
                time_origin=time_origin, get_pc_time=get_pc_time,
                inter_trial_rest_sec=5.0,
                override_duration_sec=float(config["practice"]["duration_sec"]),
            )

        # 7. 予備実験1
        if args.phase in ("all", "preliminary_1"):
            trials_1 = trial_controller.generate_trial_sequence("preliminary_1", args.subject_id)
            show_block_intro(win, "予備実験 1", len(trials_1))
            run_trial_block(
                win=win, trials=trials_1, config=config,
                input_handler=input_handler, m5_receiver=m5_receiver,
                data_logger=data_logger, trial_controller=trial_controller,
                time_origin=time_origin, get_pc_time=get_pc_time,
            )

        # 8. 中間休憩
        if args.phase == "all":
            show_break(win, float(config["mid_experiment_break"]["duration_min"]))

        # 9. 予備実験2
        if args.phase in ("all", "preliminary_2"):
            trials_2 = trial_controller.generate_trial_sequence("preliminary_2", args.subject_id)
            show_block_intro(win, "予備実験 2", len(trials_2))
            run_trial_block(
                win=win, trials=trials_2, config=config,
                input_handler=input_handler, m5_receiver=m5_receiver,
                data_logger=data_logger, trial_controller=trial_controller,
                time_origin=time_origin, get_pc_time=get_pc_time,
            )

        # 10. 事後質問紙
        run_post_questionnaire(win, data_logger)

    except KeyboardInterrupt:
        warn("実験を中止しました。これまでのデータを保存します。")
    except Exception as e:
        error(f"想定外のエラー: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # 11. 終了処理
        if m5_receiver is not None:
            try:
                samples = m5_receiver.get_buffer()
                data_logger.log_accel_samples_bulk(samples)
                m5_receiver.stop()
                info(f"M5Stack 受信統計: 取得 {m5_receiver.n_received} 件, パースエラー {m5_receiver.n_parse_errors} 件")
            except Exception as e:
                warn(f"M5Stack 終了処理エラー: {e}")
        try:
            input_handler.stop_recording()
        except Exception:
            pass
        try:
            data_logger.save_all()
            info(f"データ保存完了: {data_logger.summary()}")
        except Exception as e:
            error(f"データ保存エラー: {e}")
        try:
            win.close()
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
