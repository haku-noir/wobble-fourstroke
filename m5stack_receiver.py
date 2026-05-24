"""
m5stack_receiver.py - M5Stack 加速度データ受信

M5Stack(首下装着 IMU)からシリアル経由で送られる加速度データを
別スレッドで非同期受信し、PsychoPy タイムベースに同期したタイムスタンプを
付与してバッファに蓄積する。

データ形式(M5Stack 側 → PC):
    "<m5_timestamp_ms>,<ax>,<ay>,<az>\\n"

同期方針:
    M5Stack のローカル時計(millis())と PC の PsychoPy 時計の間で
    オフセットを計算し、受信したデータ毎に PC 側時刻に変換して保存する。

    起動時に最初の数サンプルから offset = (PC 受信時刻) - (M5 timestamp/1000)
    を推定する。受信ジッタを平均化するため最初の N サンプルで中央値を取る。

スレッド構成:
    メインスレッド: 刺激提示・記録(リアルタイム性必要)
    受信スレッド  : シリアル読み出し→バッファ蓄積(別)
    バッファアクセスは threading.Lock で保護。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional


# pyserial は遅延 import(テスト時の依存軽減)
try:
    import serial  # type: ignore
    _PYSERIAL_AVAILABLE = True
except ImportError:
    _PYSERIAL_AVAILABLE = False


@dataclass
class AccelSample:
    """単一の加速度サンプル(PC タイムベース)。"""
    time_sec: float   # PsychoPy 起点からの経過秒(time_origin を 0 とする)
    ax: float
    ay: float
    az: float


class M5StackReceiver:
    """
    M5Stack からの加速度データを別スレッドで受信する。

    使い方:
        recv = M5StackReceiver(port='COM3', baudrate=115200,
                               sampling_rate_hz=100,
                               time_origin=psychopy.core.getTime())
        recv.start()
        ...
        # 試行終了時にバッファ取得
        samples = recv.get_buffer()
        recv.clear_buffer()
        ...
        recv.stop()
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        sampling_rate_hz: int = 100,
        time_origin: Optional[float] = None,
        get_psychopy_time: Optional[Callable[[], float]] = None,
        read_timeout_sec: float = 1.0,
        sync_n_samples: int = 20,
    ):
        """
        Parameters
        ----------
        port : str
            シリアルポート('COM3', '/dev/ttyUSB0' など)
        baudrate : int
            115200 推奨
        sampling_rate_hz : int
            M5Stack 側の送信レート(動作確認のための情報。Python 側はバッファするだけ)
        time_origin : float or None
            PsychoPy タイムベースの起点(秒)。
            各サンプルの time_sec は (現在のPC時刻 - time_origin) として計算される。
            None の場合は受信開始時の時刻を起点にする。
        get_psychopy_time : callable or None
            現在の PsychoPy 時刻を返す関数。
            None の場合は psychopy.core.getTime を使う。テスト用に差し替え可能。
        read_timeout_sec : float
            シリアル読み出しタイムアウト
        sync_n_samples : int
            M5Stack ローカルクロックとのオフセット推定に使うサンプル数
        """
        if not _PYSERIAL_AVAILABLE:
            raise RuntimeError(
                "pyserial がインストールされていません: pip install pyserial"
            )

        self.port = port
        self.baudrate = baudrate
        self.sampling_rate_hz = sampling_rate_hz
        self.read_timeout_sec = read_timeout_sec
        self.sync_n_samples = sync_n_samples

        # PsychoPy 時刻取得関数(差し替え可能)
        if get_psychopy_time is None:
            try:
                from psychopy import core as psychopy_core  # type: ignore
                get_psychopy_time = psychopy_core.getTime
            except ImportError:
                # PsychoPy 不在環境では time.perf_counter() で代用
                get_psychopy_time = time.perf_counter
        self._get_pc_time = get_psychopy_time

        self._time_origin = time_origin if time_origin is not None else None

        # スレッド管理
        self._ser: Optional["serial.Serial"] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._buffer: List[AccelSample] = []
        self._buffer_lock = threading.Lock()

        # M5Stack ローカル時刻オフセット(秒)
        # offset such that  pc_time = (m5_timestamp_ms / 1000.0) + offset
        self._m5_offset: Optional[float] = None
        self._sync_samples: List[tuple[float, float]] = []  # (pc_time, m5_time_sec)

        # 統計情報
        self.n_received = 0
        self.n_parse_errors = 0

    # ----- ライフサイクル -----

    def start(self) -> None:
        """シリアルポートを開き、受信スレッドを起動する。"""
        if self._thread is not None and self._thread.is_alive():
            return

        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            timeout=self.read_timeout_sec,
        )
        # 起動直後の不安定な行を捨てる
        try:
            self._ser.reset_input_buffer()
        except Exception:
            pass

        if self._time_origin is None:
            self._time_origin = float(self._get_pc_time())

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._receive_loop,
            name="M5StackReceiver",
            daemon=True,
        )
        self._thread.start()

    def stop(self, join_timeout_sec: float = 2.0) -> None:
        """受信スレッドを停止し、シリアルを閉じる。"""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=join_timeout_sec)
            self._thread = None
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

    # ----- データ取得 -----

    def get_buffer(self) -> List[AccelSample]:
        """蓄積されたサンプルのコピーを返す。"""
        with self._buffer_lock:
            return list(self._buffer)

    def clear_buffer(self) -> None:
        """バッファをクリアする。"""
        with self._buffer_lock:
            self._buffer.clear()

    def is_synced(self) -> bool:
        """M5Stack 時刻同期が完了しているか。"""
        return self._m5_offset is not None

    # ----- 内部: 受信ループ -----

    def _receive_loop(self) -> None:
        """別スレッドで動く受信ループ。"""
        assert self._ser is not None

        while not self._stop_event.is_set():
            try:
                line = self._ser.readline()
            except Exception:
                # シリアルエラー(切断等)
                time.sleep(0.05)
                continue

            if not line:
                continue

            pc_time_raw = float(self._get_pc_time())
            try:
                text = line.decode("ascii", errors="replace").strip()
                if not text or text.startswith("#"):
                    continue
                parts = text.split(",")
                if len(parts) != 4:
                    self.n_parse_errors += 1
                    continue
                m5_t_ms = int(parts[0])
                ax = float(parts[1])
                ay = float(parts[2])
                az = float(parts[3])
            except (ValueError, IndexError):
                self.n_parse_errors += 1
                continue

            m5_t_sec = m5_t_ms / 1000.0

            # 同期: 起動直後の数サンプルでオフセット推定
            if self._m5_offset is None:
                self._sync_samples.append((pc_time_raw, m5_t_sec))
                if len(self._sync_samples) >= self.sync_n_samples:
                    # 各サンプルでの推定 offset = pc - m5
                    offsets = [pc - m5 for (pc, m5) in self._sync_samples]
                    offsets.sort()
                    # 中央値(ジッタに対してロバスト)
                    n = len(offsets)
                    median = offsets[n // 2] if n % 2 == 1 else \
                             0.5 * (offsets[n // 2 - 1] + offsets[n // 2])
                    self._m5_offset = float(median)
                continue  # 同期完了前のサンプルは保存しない

            # 同期完了後: M5Stack 側 timestamp を PC 時刻に変換し、time_origin を引く
            pc_time_from_m5 = m5_t_sec + self._m5_offset
            assert self._time_origin is not None
            relative_time = pc_time_from_m5 - self._time_origin

            sample = AccelSample(
                time_sec=relative_time,
                ax=ax, ay=ay, az=az,
            )
            with self._buffer_lock:
                self._buffer.append(sample)
            self.n_received += 1
