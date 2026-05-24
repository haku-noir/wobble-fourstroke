"""
test_button.py - ボタン入力動作確認

PsychoPy ウィンドウを開き、押下/離上イベントが正しく取れるかを確認する。
"""

from __future__ import annotations

import argparse
import sys

from input import ButtonInputHandler
from utils import load_config


def main() -> int:
    parser = argparse.ArgumentParser(description="ボタン入力動作確認")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--duration_sec", type=float, default=30.0)
    args = parser.parse_args()

    config = load_config(args.config)

    try:
        from psychopy import visual, core, event  # type: ignore
    except ImportError:
        print("[ERROR] PsychoPy が必要です。")
        return 1

    win = visual.Window(size=[640, 480], fullscr=False, color=(0, 0, 0))
    txt = visual.TextStim(
        win=win, text="", height=0.06, color="white", wrapWidth=1.8,
    )
    btn_map = config["button_mapping"]
    handler = ButtonInputHandler(btn_map)
    handler.start_recording()
    handler.set_trial_idx(1)

    clock = core.Clock()
    print(f"押されているキーを {args.duration_sec} 秒間記録します。Esc で中止。")
    while clock.getTime() < args.duration_sec:
        handler.poll()
        state = handler.get_current_state()
        n_events = len(handler.get_events())
        txt.text = (
            f"押下中: {state}    記録イベント数: {n_events}\n"
            f"残り {args.duration_sec - clock.getTime():.1f} 秒\n\n"
            f"A:{btn_map['A']}  B:{btn_map['B']}  "
            f"C:{btn_map['C']}  D:{btn_map['D']}\n"
            f"Esc 中止"
        )
        txt.draw()
        win.flip()
        if "escape" in event.getKeys(keyList=["escape"]):
            break

    handler.stop_recording()
    win.close()

    print("\n=== 記録されたイベント(先頭30件)===")
    for e in handler.get_events()[:30]:
        print(f"  t={e.time_sec:8.3f}s  {e.button}  {e.event_type}")
    print(f"\n総イベント数: {len(handler.get_events())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
