# 予備実験実装設計ドキュメント
## 4ストローク運動錯視によるベクションと身体動揺の誘導・制御 - 予備実験プログラム

**作成日**: 2026年5月20日
**対象**: Claude Code による実装作業
**実装環境**: Python (PsychoPy ベース) + M5Stack Arduino
**実施予定**: 2026年6月後半

---

## このドキュメントの目的

本ドキュメントは Claude Code が予備実験のプログラムを実装するための設計仕様書である。修論の理論的文脈・背景は別ドキュメント(`master_thesis_workdoc_v2.md`)を参照すること。本ドキュメントは実装に必要な技術仕様のみに集中する。

---

## 1. プロジェクト概要

### 1.1 実装するもの

二段階の予備実験を同一日に実施するための統合プログラム。

- **予備実験1**: WobbleStereo構造単体での双安定的運動知覚と身体動揺の現象確認
- **予備実験2**: WobbleStereo + 4ストローク運動錯視による整流効果の検証

### 1.2 主要機能

1. 視覚刺激の生成と提示(バンドパスノイズの時分割2視点切替、4ストローク重畳)
2. 被験者のリアルタイム主観報告(4ボタン押下)の記録
3. M5Stack(首下装着IMU)からの加速度データのリアルタイム受信と記録
4. 上記すべての共通タイムスタンプによる時間同期
5. 試行・ブロックの制御と条件のランダム化
6. データ保存(CSV形式)
7. 後段解析プログラム

### 1.3 実装言語・ライブラリ

- Python 3.10+ (PsychoPy 推奨環境)
- PsychoPy 2023.x 以降(視覚刺激提示、フレーム制御)
- numpy, scipy(バンドパスノイズ生成、信号処理)
- pandas(データ保存)
- pyserial(M5Stack シリアル通信)or socket(WiFi UDP 通信)
- pyyaml(設定ファイル)

M5Stack 側:
- Arduino IDE / PlatformIO
- M5Stack ライブラリ(IMU取得)

---

## 2. システム構成

### 2.1 ハードウェア構成

```
┌──────────────────┐     映像信号      ┌─────────────────────┐
│   ホストPC        │ ──────────────→  │  COBRA150 Venom     │
│   (macOS)        │                  │  曲面ドームスクリーン   │
│                  │                  │  + プロジェクタ       │
│  - PsychoPy      │                  └─────────────────────┘
│  - main.py       │
│                  │     ボタン信号    ┌─────────────────────┐
│                  │ ←──────────────  │  ボタンコントローラ    │
│                  │                  │  (4ボタン)           │
│                  │                  └─────────────────────┘
│                  │
│                  │  Serial/WiFi    ┌─────────────────────┐
│                  │ ←──────────────  │  M5Stack (首下装着)  │
│                  │                  │  IMU (加速度三軸)     │
└──────────────────┘                  └─────────────────────┘
        │
        ▼
   [データ保存]
   - CSV ファイル
```

### 2.2 ソフトウェア構成

```
┌───────────────────────────────────────────────┐
│              main.py (エントリポイント)          │
└───────────────────────────────────────────────┘
                       │
   ┌───────────────────┼───────────────────────┐
   ▼                   ▼                       ▼
┌───────┐         ┌──────────┐           ┌──────────┐
│stimulus│        │trial_     │          │data_      │
│.py    │         │controller│           │logger.py │
│       │         │.py       │           │          │
└───────┘         └──────────┘           └──────────┘
   │                   │                       ▲
   │                   ▼                       │
   │              ┌──────────┐                 │
   │              │input.py  │─────────────────┤
   │              │(ボタン)  │                 │
   │              └──────────┘                 │
   │                                           │
   │              ┌──────────────┐             │
   └─────────────→│m5stack_      │─────────────┘
                  │receiver.py   │
                  │(別スレッド)    │
                  └──────────────┘
```

---

## 3. ファイル構成

```
experiment/
├── README.md                      # セットアップ手順、実行方法
├── config.yaml                    # 実験パラメータ設定
├── requirements.txt               # Python 依存ライブラリ
├── main.py                        # エントリポイント
├── stimulus.py                    # 刺激生成・提示
├── input.py                       # ボタン押下記録
├── m5stack_receiver.py            # M5Stack 通信
├── data_logger.py                 # データ保存
├── trial_controller.py            # 試行・ブロック制御
├── utils.py                       # ユーティリティ関数
├── m5stack/
│   └── m5stack_imu.ino           # M5Stack 側 Arduino スケッチ
└── analysis/
    ├── analyze.py                 # 基本解析
    ├── plot.py                    # 可視化
    └── stats.py                   # 統計検定

data/
└── <subject_id>_<datetime>/
    ├── metadata.yaml              # 試行メタデータ
    ├── button_events.csv          # ボタン押下イベント
    ├── accel_data.csv             # 加速度データ
    ├── stimulus_events.csv        # 刺激提示イベント
    └── post_questionnaire.yaml    # 事後質問紙
```

---

## 4. 主要モジュールの仕様

### 4.1 stimulus.py — 刺激生成・提示

#### 4.1.1 バンドパスノイズの生成

```python
def generate_bandpass_noise(
    width: int,           # 画像幅(ピクセル)
    height: int,          # 画像高(ピクセル)
    center_cpd: float,    # 中心空間周波数 (cycles/degree)
    bandwidth_oct: float, # 帯域幅 (octave、片側)
    pixels_per_degree: float,  # 1度あたりピクセル数
    seed: int = None      # 乱数シード
) -> np.ndarray:
    """
    2D バンドパスノイズ画像を生成する。

    手順:
    1. 同サイズの白色ガウスノイズを生成
    2. 2D FFTで周波数領域に変換
    3. 帯域通過フィルタ(中心周波数 center_cpd、帯域幅 ±bandwidth_oct)を適用
    4. 逆FFTで画像領域に戻す
    5. -1 〜 +1 の範囲に正規化

    Returns: 2D numpy array (height, width)、値域 -1 〜 +1
    """
```

実装ポイント:
- `pixels_per_degree` は装置仕様から計算(1 arcmin = 1.69 px の逆数 ≒ 35.5 px/degree)
- 帯域通過フィルタは周波数領域での円対称ガウシアン関数(中心周波数 center_cpd、標準偏差を bandwidth_oct から計算)
- 各試行で異なる乱数シードを使う(被験者が刺激を記憶しないようにする)

#### 4.1.2 視点画像の生成(WobbleStereo)

```python
def generate_view_pair(
    base_noise: np.ndarray,  # 基本ノイズ画像
    disparity_px: int        # 視差量(ピクセル)
) -> tuple[np.ndarray, np.ndarray]:
    """
    視点1(左視点)と視点2(右視点)の画像ペアを生成する。

    視点1: base_noise を -disparity_px/2 だけ水平シフト
    視点2: base_noise を +disparity_px/2 だけ水平シフト

    シフトはピクセル単位、足りない部分は隣接画像で wrap または zero-padding(zero-padding 推奨)

    Returns: (view_1, view_2) の tuple
    """
```

#### 4.1.3 時分割提示(WobbleStereo 単体、予備実験1)

```python
def present_wobble_stereo(
    view_1: np.ndarray,
    view_2: np.ndarray,
    switch_period_ms: float,    # 切替周期 T (ms)
    duration_sec: float,         # 試行時間(秒)
    refresh_rate_hz: float,      # ディスプレイのリフレッシュレート
    win: psychopy.visual.Window, # PsychoPy ウィンドウ
    log_callback: callable       # 各フレーム提示時刻をログするコールバック
):
    """
    視点1と視点2を switch_period_ms ごとに交互に提示する。

    手順:
    1. 切替周期をフレーム数に換算: frames_per_switch = round(switch_period_ms / 1000 * refresh_rate_hz)
    2. 総試行フレーム数: total_frames = round(duration_sec * refresh_rate_hz)
    3. 各フレームで、現在のフレーム番号が偶数番目の switch なら view_1、奇数番目なら view_2 を表示
    4. win.flip() のたびに log_callback(frame_idx, current_view) を呼ぶ
    """
```

実装ポイント:
- フレーム単位の精密制御(時間ベースではなくフレームベース)
- 各フレームの提示時刻を記録(タイムスタンプ整合のため)
- 切替周期はリフレッシュレートの整数倍に丸める(例: 60Hzで100ms → 6フレーム、50msは強制的に3フレームに丸めるなど)

#### 4.1.4 4ストローク重畳(予備実験2)

4ストローク運動錯視の実装方針:

**理論背景**: 4ストローク運動錯視は、4フレーム周期のパターンで一方向の運動を強める手法。Anstis & Mather (1985) の原典では、輝度反転を組み合わせる方式。Kawabe & Nishida (2018) はカラー画像での実装を示した。

**本研究での実装案**:

WobbleStereo構造(視点1/視点2 の2フレーム周期)に対し、4ストロークの位相を加えて4フレーム周期にする。

具体的なフレーム列:

```
通常の WobbleStereo(対照、4ストロークなし):
  [view_1, view_2, view_1, view_2, ...] (2フレーム周期)

4ストローク +方向:
  [view_1, view_2, view_1_inverted, view_2_inverted, ...]
  (4フレーム周期、後半2フレームはコントラスト反転)

4ストローク −方向:
  [view_2, view_1, view_2_inverted, view_1_inverted, ...]
  (4ストローク+の時間反転に相当)
```

`view_inverted` は元画像のコントラスト反転(明暗を逆にした画像)。

```python
def present_with_four_stroke(
    view_1: np.ndarray,
    view_2: np.ndarray,
    four_stroke_phase: str,     # "none", "positive", "negative"
    switch_period_ms: float,
    duration_sec: float,
    refresh_rate_hz: float,
    win: psychopy.visual.Window,
    log_callback: callable
):
    """
    4ストローク位相を含めた時分割提示。

    four_stroke_phase:
        "none":     [view_1, view_2] 周期(WobbleStereo単体と同じ)
        "positive": [view_1, view_2, ¬view_1, ¬view_2] 周期
        "negative": [view_2, view_1, ¬view_2, ¬view_1] 周期

    各フレームの提示時刻を log_callback でログする。
    """
```

**重要な注意**:
- 4ストロークの実装は先生との議論で詰める必要がある可能性が高い
- 上記の実装案は文献ベースの推定であり、本研究の文脈での「整流方向」と「視差方向」の対応を再確認すべき
- 実装時に対面確認するか、Anstis & Mather (1985)、Kawabe & Nishida (2018) を参照して詰める
- 実装後、研究室内で短時間提示してみて「方向性運動」が知覚されるかを確認する(検証実験前のサニティチェック)

### 4.2 input.py — ボタン押下記録

#### 4.2.1 機能

4つのボタンの押下/離上イベントを取得し、タイムスタンプ付きで記録する。

```python
class ButtonInputHandler:
    """
    4ボタンの押下状態を監視する。
    キーボードまたはボタンボックスからの入力を扱う。

    ボタン割当(キーボード使用時の例):
        A (振動)       → 'a' キー
        B (方向性 +)   → 'b' キー
        C (方向性 −)   → 'c' キー
        D (その他)     → 'd' キー

    実機ボタンボックス使用時は適切に置き換える。
    """

    def __init__(self, key_mapping: dict):
        ...

    def start_recording(self):
        """記録開始"""
        ...

    def get_current_state(self) -> str:
        """現在押されているボタンを返す('A','B','C','D','none')"""
        ...

    def get_events(self) -> list:
        """記録された全イベントを返す(時刻、ボタン、押下/離上)"""
        ...
```

実装ポイント:
- 押下と離上の両方のイベントを記録(holding time 計算のため)
- 同時押しを許容するか? → 原則的には一つだけ押す教示。同時押しがあれば「その他(D)」相当として扱う
- ボタンの記録は PsychoPy の `event` モジュール、または `psychopy.iohub` で実装可能
- iohub の方が高精度なタイムスタンプが得られる(推奨)

### 4.3 m5stack_receiver.py — M5Stack 通信

#### 4.3.1 通信方式

選択肢(用相談):
- **Serial(USB)**: 安定、有線、低レイテンシ。実装が単純。推奨。
- **WiFi (UDP)**: 無線、被験者の動きを妨げない。実装やや複雑。
- **BLE**: 無線、低消費電力。実装複雑、レイテンシ大。

ここでは Serial を仮想定。確定後に必要なら変更。

#### 4.3.2 機能

```python
class M5StackReceiver:
    """
    M5Stack からの加速度データを別スレッドで受信し、共有バッファに蓄積する。
    """

    def __init__(
        self,
        port: str,                  # シリアルポート('COM3' など)
        baudrate: int = 115200,
        sampling_rate_hz: int = 100,
        time_origin: float = None   # 共通タイムスタンプの起点(PsychoPy getTime() の値)
    ):
        ...

    def start(self):
        """受信スレッドを開始"""
        ...

    def stop(self):
        """受信スレッドを停止"""
        ...

    def get_buffer(self) -> list:
        """蓄積された加速度データを返す(時刻、ax, ay, az)"""
        ...
```

実装ポイント:
- 別スレッドで非同期受信(メインスレッドの刺激提示を阻害しない)
- M5Stack 側でローカルクロックを送信し、起動時のオフセット計算でPC時刻と同期
- バッファはスレッドセーフ(threading.Lock または queue.Queue)
- データ形式は CSV ライク(例: `<m5_timestamp_ms>,<ax>,<ay>,<az>\n`)

#### 4.3.3 M5Stack 側(m5stack_imu.ino)

```cpp
// 概要:
// 1. 起動時に M5Stack のローカル時刻をリセット(millis() を基準とする)
// 2. 100Hz(10ms周期)で IMU データを取得
// 3. シリアル経由で "<timestamp_ms>,<ax>,<ay>,<az>\n" 形式で送信
// 4. ホストPC側で起動時に時刻同期(オフセット計算)を行う

#include <M5Stack.h>  // または M5Unified, M5Core2 など使用機種に応じて

void setup() {
    M5.begin();
    M5.IMU.Init();
    Serial.begin(115200);
}

void loop() {
    float ax, ay, az;
    M5.IMU.getAccelData(&ax, &ay, &az);
    unsigned long t = millis();
    Serial.printf("%lu,%.6f,%.6f,%.6f\n", t, ax, ay, az);
    delay(10);  // 100Hz
}
```

実装ポイント:
- 使用する M5Stack の機種を確認(M5Stack Core、Core2、ATOM、Gray など、IMU の種類が異なる)
- 100Hz が安定して出るか確認(M5Stack の処理能力次第)、必要なら 50Hz に下げる
- 単位: m/s^2 か G か、機種により異なる(コメントで明記)

### 4.4 trial_controller.py — 試行・ブロック制御

```python
class TrialController:
    """
    試行・ブロック・条件の流れを制御する。
    """

    def __init__(self, config: dict):
        ...

    def generate_trial_sequence(
        self,
        experiment_phase: str,  # "preliminary_1" or "preliminary_2"
        subject_id: str
    ) -> list:
        """
        条件をランダム化した試行列を生成する。

        予備実験1: 4条件 × 3試行 = 12試行
        予備実験2: 12条件 × 3試行 = 36試行

        条件提示順序を被験者ごとに完全ランダム化。
        4ストローク順序制約: 連続試行で同方向の4ストロークが提示されないよう調整(予備2のみ)。

        Returns: list of dict, each containing:
            - trial_index: int
            - condition: dict(switch_period_ms, disparity_arcmin, four_stroke_phase)
            - block_index: int
        """
        ...

    def run_trial(
        self,
        trial: dict,
        stimulus_module,
        input_handler,
        data_logger
    ):
        """1試行を実行"""
        ...
```

### 4.5 data_logger.py — データ保存

```python
class DataLogger:
    """
    実験中のすべてのイベントをタイムスタンプ付きで記録する。
    """

    def __init__(self, subject_id: str, output_dir: str):
        ...

    def log_button_event(self, time: float, button: str, event_type: str):
        """ボタン押下/離上イベントを記録"""
        ...

    def log_accel_data(self, time: float, ax: float, ay: float, az: float):
        """加速度データを記録"""
        ...

    def log_stimulus_event(self, time: float, frame_idx: int, view_idx: int, 
                          contrast_inverted: bool, trial_idx: int):
        """刺激提示イベントを記録"""
        ...

    def log_trial_meta(self, trial: dict, start_time: float, end_time: float):
        """試行メタデータを記録"""
        ...

    def save_all(self):
        """すべてのデータを CSV / YAML に保存"""
        ...
```

### 4.6 main.py — エントリポイント

実験全体の流れを統括する:

```python
def main():
    # 1. 設定ファイル読み込み
    config = load_config("config.yaml")

    # 2. 被験者情報入力
    subject_id = input_subject_info()

    # 3. 出力ディレクトリ作成
    output_dir = create_output_dir(subject_id)

    # 4. PsychoPy ウィンドウ作成
    win = setup_window(config)

    # 5. 各モジュール初期化
    data_logger = DataLogger(subject_id, output_dir)
    input_handler = ButtonInputHandler(config['button_mapping'])
    m5_receiver = M5StackReceiver(config['m5stack'], time_origin=psychopy.core.getTime())
    trial_controller = TrialController(config)

    # 6. 教示・練習試行
    show_instructions(win)
    run_practice_trials(...)

    # 7. 予備実験1
    m5_receiver.start()
    trials_1 = trial_controller.generate_trial_sequence("preliminary_1", subject_id)
    for trial in trials_1:
        trial_controller.run_trial(trial, stimulus, input_handler, data_logger)

    # 8. 中間休憩
    show_break_message(win, duration_min=15)

    # 9. 予備実験2
    trials_2 = trial_controller.generate_trial_sequence("preliminary_2", subject_id)
    for trial in trials_2:
        trial_controller.run_trial(trial, stimulus, input_handler, data_logger)

    # 10. 事後質問紙
    run_post_questionnaire(win, data_logger)

    # 11. 終了処理
    m5_receiver.stop()
    data_logger.save_all()
    win.close()

if __name__ == "__main__":
    main()
```

---

## 5. パラメータ仕様(config.yaml)

```yaml
# 実験全体
experiment:
  name: "wobble_stereo_four_stroke"
  version: "v1.0"
  output_base_dir: "../data"

# 装置仕様
display:
  device: "COBRA150_Venom"
  resolution_width: 3840    # 4K相当(実機による)
  resolution_height: 2160
  refresh_rate_hz: 60       # 確定後に更新
  horizontal_fov_deg: 150
  vertical_fov_deg: 66
  pixels_per_degree: 35.5   # 1.69 arcmin/pix の逆数換算
  observation_distance_mm: 900  # ドーム中心

# 刺激パラメータ
stimulus:
  bandpass_noise:
    center_cpd: 3.0          # 中心空間周波数
    bandwidth_oct: 1.0        # 帯域幅(片側)
    image_width_deg: 150      # 表示する刺激の視野角
    image_height_deg: 66

  # 予備実験1: 4条件
  preliminary_1_conditions:
    - {switch_period_ms: 100, disparity_arcmin: 10, four_stroke: "none"}
    - {switch_period_ms: 100, disparity_arcmin: 20, four_stroke: "none"}
    - {switch_period_ms: 200, disparity_arcmin: 10, four_stroke: "none"}
    - {switch_period_ms: 200, disparity_arcmin: 20, four_stroke: "none"}

  # 予備実験2: 12条件
  preliminary_2_conditions:
    - {switch_period_ms: 100, disparity_arcmin: 10, four_stroke: "none"}
    - {switch_period_ms: 100, disparity_arcmin: 10, four_stroke: "positive"}
    - {switch_period_ms: 100, disparity_arcmin: 10, four_stroke: "negative"}
    - {switch_period_ms: 100, disparity_arcmin: 20, four_stroke: "none"}
    - {switch_period_ms: 100, disparity_arcmin: 20, four_stroke: "positive"}
    - {switch_period_ms: 100, disparity_arcmin: 20, four_stroke: "negative"}
    - {switch_period_ms: 200, disparity_arcmin: 10, four_stroke: "none"}
    - {switch_period_ms: 200, disparity_arcmin: 10, four_stroke: "positive"}
    - {switch_period_ms: 200, disparity_arcmin: 10, four_stroke: "negative"}
    - {switch_period_ms: 200, disparity_arcmin: 20, four_stroke: "none"}
    - {switch_period_ms: 200, disparity_arcmin: 20, four_stroke: "positive"}
    - {switch_period_ms: 200, disparity_arcmin: 20, four_stroke: "negative"}

# 試行構造
trial:
  duration_sec: 60          # 1試行の長さ
  inter_trial_rest_sec: 15  # 試行間休憩
  trials_per_condition: 3   # 各条件の試行数
  inter_block_rest_sec: 120 # ブロック間休憩
  randomize_order: true     # 条件提示順序のランダム化

# 中間休憩
mid_experiment_break:
  duration_min: 15

# 主観報告
button_mapping:
  A: "a"  # 振動
  B: "b"  # 方向性 +
  C: "c"  # 方向性 −
  D: "d"  # その他

# M5Stack
m5stack:
  communication: "serial"   # "serial" or "wifi"
  port: "COM3"              # 環境に応じて
  baudrate: 115200
  sampling_rate_hz: 100
  device_type: "M5Stack_Core2"  # 機種に応じて

# 練習試行
practice:
  enable: true
  num_trials: 3
  use_fixed_conditions: true  # 練習用の代表条件
```

---

## 6. データフォーマット

### 6.1 button_events.csv

```csv
time_sec,button,event_type,trial_idx
0.5,A,press,1
3.2,A,release,1
3.2,B,press,1
...
```

`time_sec` は PsychoPy 開始からの経過秒数。`event_type` は `press` or `release`。

### 6.2 accel_data.csv

```csv
time_sec,ax,ay,az
0.001,0.012,0.003,9.811
0.011,0.013,0.002,9.810
...
```

`time_sec` は PsychoPy のタイムベースに同期した秒数。`ax, ay, az` は m/s^2 単位(M5Stack 側の単位に合わせる)。

### 6.3 stimulus_events.csv

```csv
time_sec,trial_idx,frame_idx,view_idx,contrast_inverted,switch_period_ms,disparity_arcmin,four_stroke
0.000,1,0,1,false,100,10,none
0.0167,1,1,1,false,100,10,none
0.0333,1,2,1,false,100,10,none
...
0.100,1,6,2,false,100,10,none
...
```

`view_idx` は 1 (view_1) or 2 (view_2)。`contrast_inverted` は4ストローク用の輝度反転フラグ。

### 6.4 metadata.yaml

```yaml
subject_id: "S001"
experiment_date: "2026-06-15"
start_time: "13:00:00"
end_time: "14:35:00"
config_version: "v1.0"
experimenter: "Hatano"
notes: ""

# 試行ごと
trials:
  - trial_idx: 1
    block_idx: 1
    phase: "preliminary_1"
    condition: {switch_period_ms: 100, disparity_arcmin: 10, four_stroke: "none"}
    start_time_sec: 30.0
    end_time_sec: 90.0
    rng_seed: 12345
  ...
```

### 6.5 post_questionnaire.yaml

```yaml
subject_id: "S001"
overall_experience:
  primary_perception: "vibration_with_occasional_direction"
  stereoscopic_impression: 3  # 1-7 のリッカート尺度
  directional_bias_overall: "slight_+_direction"
free_text_comments: |
  特に切替が速い条件で、振動が強く感じられた。
  方向はあまり一定しなかった。
```

---

## 7. 実行手順

### 7.1 セットアップ

1. Python 環境を準備(Python 3.10+ + PsychoPy)
   ```
   pip install -r requirements.txt
   ```

2. M5Stack に Arduino スケッチを書き込み
   - `m5stack/m5stack_imu.ino` を機種に合わせて編集
   - PlatformIO または Arduino IDE で書き込み

3. config.yaml をハードウェア環境に合わせて編集
   - `display.refresh_rate_hz`: プロジェクタの実測値
   - `m5stack.port`: M5Stack の接続ポート
   - `button_mapping`: 使用するキーやボタン

4. 動作確認
   - `python test_stimulus.py` でバンドパスノイズと時分割提示の動作確認
   - `python test_m5stack.py` で M5Stack の受信確認
   - `python test_button.py` でボタン押下の取得確認

### 7.2 実験実施

```bash
python main.py --subject_id S001
```

実験フロー:
1. 教示
2. 練習試行(3試行)
3. 予備実験1(12試行 = 4条件 × 3試行)
4. 中間休憩(15分)
5. 予備実験2(36試行 = 12条件 × 3試行)
6. 事後質問紙

### 7.3 データ確認

実験終了後、`data/<subject_id>_<datetime>/` 以下に保存されたファイルを確認。

```bash
python analysis/analyze.py --subject_id S001
```

---

## 8. 解析プログラム仕様

### 8.1 analyze.py — 基本解析

機能:
1. ボタンイベントから三解釈の確率分布、holding time 分布を計算
2. 加速度データを姿勢角(roll/pitch)に変換
3. 加速度の振動成分(BPF + スペクトル解析)を抽出
4. 加速度の低周波成分(0.1 Hz以下)を抽出
5. ボタンイベントと加速度の時間同期解析(解釈別の加速度パターン)
6. 刺激パラメータの関数としての効果量関数を推定

出力:
- `analysis/<subject_id>/`:
  - `interpretation_distribution.csv`: 三解釈の確率分布(条件別)
  - `holding_time_distribution.csv`: holding time 分布
  - `accel_features.csv`: 加速度の振動成分・方向偏り(条件別)
  - `correlation.csv`: 刺激-加速度相関(条件別)
  - `effect_size_function.csv`: 効果量関数

### 8.2 plot.py — 可視化

主要な可視化:
- 三解釈の確率分布(条件別の棒グラフ)
- holding time 分布(ヒストグラム)
- 加速度時系列(条件別)
- 効果量関数(刺激パラメータ × 応答強度のヒートマップ)
- 解釈別の加速度パターン(振動条件 vs 方向性条件)

### 8.3 stats.py — 統計検定

被験者内の効果を中心とした統計:
- 条件間の三解釈確率の比較(混合効果モデル推奨)
- 4ストローク位相と方向性運動解釈の対応(分割表)
- 加速度の方向偏りと4ストローク位相の相関

被験者数が少ない(5〜10名)ため、頻度主義の検定よりも効果量推定とベイズ的アプローチが望ましい。

---

## 9. 未確定事項・確認事項

実装着手前に確認すべき項目:

| 項目 | 内容 | 確認方法 |
|---|---|---|
| プロジェクタのリフレッシュレート | 60Hz / 120Hz / その他 | COBRA150の付属プロジェクタ仕様確認 |
| プロジェクタの実解像度 | 4K Native か 8K E-Shift か | 実機確認 |
| M5Stack の機種 | Core / Core2 / Gray など | 研究室在庫確認 |
| M5Stack の通信方式 | Serial / WiFi / BLE | 動作確認後決定 |
| ボタンコントローラ | キーボード / ボタンボックス | 機材確認 |
| ホストPCのスペック | リアルタイム提示・受信に十分か | 動作確認 |
| 倫理審査 | 申請済みか、承認時期 | 研究室で確認 |

### 4ストロークの実装方針の確認

本ドキュメントで提示した4ストロークの実装案(視点切替 + コントラスト反転)は、文献から推定した標準的な方式。本研究の文脈で正しい実装になっているか、確認すること。具体的には:

- 整流方向 +/− が、姿勢角偏り +/− と直接対応するか
- 視差方向(+ or −)と整流方向(+ or −)の関係
- フレーム順序の細部(コントラスト反転のタイミング)

実装後、研究室内で短時間提示してみて「方向性運動が知覚されるか」「方向に偏りが感じられるか」のサニティチェックを必ず行う。

---

## 10. 参考文献

実装に参照すべき主要文献:

1. **Anstis, S. & Mather, G. (1985).** The aperture problem with apparent motion through narrow slits. *Perception*, 14(2), 167-179.
   → 4ストロークの原典

2. **Kawabe, T. & Nishida, S. (2018).** Reduction of Flicker in Four-Stroke Motion of Color Images. *i-Perception*, 9(1).
   → カラー画像での4ストローク適用、本研究の直接先行研究

3. **Brascamp, J. W. et al. (2005).** Distributions of alternation rates in various forms of bistable perception. *Journal of Vision*, 5(4):1.
   → holding time分布の標準解析

4. **Lestienne, F., Soechting, J., & Berthoz, A. (1977).** Postural readjustments induced by linear motion of visual scenes. *Experimental Brain Research*, 28(3-4).
   → 視覚誘導性姿勢制御の標準

5. **Peirce, J. W. (2007).** PsychoPy—Psychophysics software in Python. *Journal of Neuroscience Methods*, 162(1-2), 8-13.
   → PsychoPy の引用元

---

## 11. 開発の進め方(Claude Code 向け)

推奨する実装順序:

1. **環境構築とテストデータ生成**
   - requirements.txt のインストール
   - test_stimulus.py で簡単なノイズ画像生成と表示確認

2. **stimulus.py の実装**
   - バンドパスノイズ生成関数
   - 視点画像生成関数
   - 時分割提示関数(まずは WobbleStereo 単体)
   - 4ストローク版

3. **input.py の実装**
   - ボタン押下記録(キーボード版から始める)

4. **m5stack_receiver.py と m5stack_imu.ino の実装**
   - まず M5Stack 側のスケッチを動かす
   - シリアル受信を Python 側で実装
   - 時刻同期の動作確認

5. **data_logger.py の実装**
   - 各データ種類の CSV 保存

6. **trial_controller.py と main.py の実装**
   - 試行制御と全体フロー

7. **動作確認とデバッグ**
   - 全体の通し動作
   - データ整合性チェック

8. **解析プログラム(analysis/)の実装**
   - 基本解析と可視化

各ステップで動作確認し、問題があれば早期に発見する。前段が不安定なまま次に進まない。

---
