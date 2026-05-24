"""
input.py - ボタン押下記録モジュール

4 ボタンの押下/離上イベントを取得し、タイムスタンプ付きで記録する。

割当(キーボード使用時のデフォルト):
    A (振動)       → 'a' キー
    B (方向性 +)   → 'b' キー
    C (方向性 −)   → 'c' キー
    D (その他)     → 'd' キー

実装方針:
    - 高精度タイムスタンプのために PsychoPy iohub を優先
    - iohub が使えない環境では psychopy.event にフォールバック
    - 押下と離上の両方を記録(holding time 解析のため)
    - 押下中のボタンの「現在状態」も取得可能
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


# iohub と psychopy.event のインポートは遅延(テスト時の負担軽減)
try:
    from psychopy.iohub.client import launchHubServer  # type: ignore
    _IOHUB_AVAILABLE = True
except ImportError:
    _IOHUB_AVAILABLE = False

try:
    from psychopy import event as psychopy_event  # type: ignore
    _PSYCHOPY_EVENT_AVAILABLE = True
except ImportError:
    _PSYCHOPY_EVENT_AVAILABLE = False


@dataclass
class ButtonEvent:
    """単一のボタンイベント。"""
    time_sec: float       # PsychoPy タイムベース上の時刻(秒)
    button: str           # 'A', 'B', 'C', 'D'
    event_type: str       # 'press' or 'release'
    trial_idx: int = -1   # 後段で付与(記録時点では -1)


class ButtonInputHandler:
    """
    4 ボタンの押下/離上を監視する。

    使い方:
        handler = ButtonInputHandler({'A': 'a', 'B': 'b', 'C': 'c', 'D': 'd'})
        handler.start_recording()
        ...
        # 試行中に poll() を呼ぶ(刺激ループの中で十分)
        handler.poll()
        ...
        events = handler.get_events()
    """

    VALID_BUTTONS = ("A", "B", "C", "D")

    def __init__(
        self,
        key_mapping: Dict[str, str],
        use_iohub: bool = True,
    ):
        # 妥当性チェック
        for btn in self.VALID_BUTTONS:
            if btn not in key_mapping:
                raise ValueError(f"key_mapping にボタン '{btn}' の定義がない: {key_mapping}")

        self.key_mapping = {b: k.lower() for b, k in key_mapping.items()}
        # キー → ボタン名 の逆引き
        self._key_to_button: Dict[str, str] = {
            k: b for b, k in self.key_mapping.items()
        }

        self.use_iohub = use_iohub and _IOHUB_AVAILABLE
        if use_iohub and not _IOHUB_AVAILABLE:
            print("[WARN] iohub が利用不可。psychopy.event にフォールバックします。")

        # 内部状態
        self._io = None
        self._keyboard = None
        self._events: List[ButtonEvent] = []
        self._currently_pressed: Dict[str, float] = {}  # button → press_time
        self._current_trial_idx: int = -1
        self._recording: bool = False

    # ----- ライフサイクル -----

    def start_recording(self) -> None:
        """記録を開始する。"""
        if self._recording:
            return

        if self.use_iohub:
            self._io = launchHubServer(
                experiment_code="wobble_stereo",
                session_code="default",
            )
            self._keyboard = self._io.devices.keyboard
        else:
            if not _PSYCHOPY_EVENT_AVAILABLE:
                raise RuntimeError(
                    "PsychoPy が利用できないため入力記録ができません。"
                )
            # event モジュールはバッファをクリアして開始
            psychopy_event.clearEvents()

        self._recording = True

    def stop_recording(self) -> None:
        """記録を終了する。"""
        if not self._recording:
            return

        # 試行終了時点で押下中のボタンに対しては release を付与しない
        # (試行をまたぐ holding は別途解析側で扱う)
        # 必要なら release を強制付与する設計に変えること。

        if self.use_iohub and self._io is not None:
            try:
                self._io.quit()
            except Exception:
                pass
            self._io = None
            self._keyboard = None

        self._recording = False

    # ----- 試行紐付け -----

    def set_trial_idx(self, trial_idx: int) -> None:
        """以降のイベントに付与する trial_idx を設定する。"""
        self._current_trial_idx = trial_idx

    # ----- ポーリング -----

    def poll(self) -> None:
        """
        新しいイベントを取得して内部バッファに溜める。
        刺激ループの各フレームで呼ばれることを想定。
        """
        if not self._recording:
            return

        if self.use_iohub and self._keyboard is not None:
            self._poll_iohub()
        else:
            self._poll_psychopy_event()

    def _poll_iohub(self) -> None:
        # iohub の押下/離上イベントを直接取れる
        kb_events = self._keyboard.getKeys(clear=True)
        for ev in kb_events:
            key = ev.key.lower()
            btn = self._key_to_button.get(key)
            if btn is None:
                continue
            self._record_event(btn, "press", ev.time)
            # iohub の release を取得するために getKeys は両方返す設定が必要
        rel_events = self._keyboard.getReleases(clear=True) \
            if hasattr(self._keyboard, "getReleases") else []
        for ev in rel_events:
            key = ev.key.lower()
            btn = self._key_to_button.get(key)
            if btn is None:
                continue
            self._record_event(btn, "release", ev.time)

    def _poll_psychopy_event(self) -> None:
        # psychopy.event は通常 press しか返さない。離上は手動推定するしかない。
        # → 簡易実装として「次の poll で同じキーが報告されない=離上」と扱う。
        # 厳密にやるなら getKeys ではなく iohub を使うこと。
        from psychopy import core as psychopy_core  # 遅延 import

        keys = psychopy_event.getKeys(
            keyList=list(self._key_to_button.keys()),
            timeStamped=True,
        )
        for key, t in keys:
            btn = self._key_to_button.get(key.lower())
            if btn is None:
                continue
            # 既に押下中なら無視(オートリピート対策)
            if btn in self._currently_pressed:
                continue
            self._record_event(btn, "press", t)

        # 離上は推定できないため、release イベントは記録しない。
        # ※ holding time の正確な解析には iohub が必須であることを明記。

    # ----- 状態取得 -----

    def get_current_state(self) -> str:
        """
        現在押されているボタンを返す。
        複数押されている場合は 'D' (その他) として扱う。
        押されていなければ 'none'。
        """
        pressed = list(self._currently_pressed.keys())
        if len(pressed) == 0:
            return "none"
        elif len(pressed) == 1:
            return pressed[0]
        else:
            return "D"  # 同時押し → その他

    def get_events(self) -> List[ButtonEvent]:
        """記録されたイベントのコピーを返す。"""
        return list(self._events)

    def clear_events(self) -> None:
        """イベントバッファをクリアする(試行間のリセット用、通常は不要)。"""
        self._events.clear()
        self._currently_pressed.clear()

    # ----- 内部 -----

    def _record_event(self, button: str, event_type: str, time_sec: float) -> None:
        self._events.append(
            ButtonEvent(
                time_sec=float(time_sec),
                button=button,
                event_type=event_type,
                trial_idx=self._current_trial_idx,
            )
        )
        if event_type == "press":
            self._currently_pressed[button] = float(time_sec)
        elif event_type == "release":
            self._currently_pressed.pop(button, None)
