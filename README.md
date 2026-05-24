# WobbleStereo + 4ストローク予備実験プログラム

人間情報工学講座での感覚統合・ベクション研究のための予備実験プログラム。
仕様書 `experiment_design_for_claude_code.md` v1.0 に準拠。

---

## 構成

- **予備実験1**(WobbleStereo 単体): 4 条件 × 3 試行 = 12 試行
  - WobbleStereo 構造単体での双安定知覚および身体動揺の現象確認
- **予備実験2**(WobbleStereo + 4ストローク運動錯視): 12 条件 × 3 試行 = 36 試行
  - 4 ストロークが及ぼす整流効果(方向性運動の優位化)の検証
- 各試行 60 秒、試行間休憩 15 秒、ブロック間 120 秒、中間休憩 15 分

---

## ディレクトリ構成

```
experiment/
├── README.md              ← この文書
├── config.yaml            ← 全実験パラメータ
├── requirements.txt
├── main.py                ← エントリポイント
├── stimulus.py            ← 刺激生成・提示
├── input.py               ← ボタン入力記録
├── m5stack_receiver.py    ← M5Stack シリアル受信(別スレッド)
├── data_logger.py         ← データ保存(CSV/YAML)
├── trial_controller.py    ← 試行・ブロック制御
├── utils.py               ← ユーティリティ
├── test_stimulus.py       ← 刺激動作確認
├── test_m5stack.py        ← M5Stack 動作確認
├── test_button.py         ← ボタン動作確認
├── m5stack/
│   └── m5stack_imu.ino    ← Arduino スケッチ(M5Stack 側)
└── analysis/
    ├── analyze.py         ← 基本解析(解釈分布、加速度特徴量)
    ├── plot.py            ← 可視化
    └── stats.py           ← 統計検定
```

---

## セットアップ

### 1. ホスト PC(macOS 想定)

```bash
# Python 環境(3.10+ 推奨、PsychoPy が 3.12 でやや不安定なら 3.10/3.11)
python -m venv venv
source venv/bin/activate

pip install -r requirements.txt
```

PsychoPy のインストールでつまずく場合は公式ドキュメント参照:
<https://www.psychopy.org/download.html>

### 2. M5Stack(IMU 装置)

1. Arduino IDE に M5Stack ライブラリをインストール
   - M5Core2 想定。他機種を使うときは `m5stack/m5stack_imu.ino` 冒頭の
     `#include <M5Core2.h>` を機種に合わせて変更
2. `m5stack/m5stack_imu.ino` を書き込み
3. USB シリアルで PC と接続
4. デバイスマネージャーで COM ポートを確認し、`config.yaml` の `m5stack.port` を更新

### 3. ディスプレイの校正

`config.yaml` の `display` 配下を装置に合わせて調整:

- `refresh_rate_hz` : 実測値(test_stimulus.py または main.py 起動時に PsychoPy が
  実測した値が `[INFO] 実測リフレッシュレート: ...` として表示される)
- `pixels_per_degree` : 観察距離と画素ピッチから計算
- `resolution_width`, `resolution_height` : 投影解像度

---

## 動作確認手順

本実験前に以下を必ず実施。

### 1. 刺激の動作確認

```bash
python test_stimulus.py
```

- `./test_output/test_stimulus_noise.png` / `test_stimulus_spectrum.png` を確認
  - ノイズに中心周波数 3 cpd 付近のリング状スペクトルが見える
  - view_1 / view_2 が水平にシフトしている
- PsychoPy 提示テストで各条件 5 秒ずつ提示される(Esc で中止)

### 2. M5Stack 受信確認

```bash
python test_m5stack.py
```

- 10 秒間データを受信し、サンプリングレート (約 100 Hz)、
  時刻同期(同期済)、パースエラー数を表示
- 静置状態で `az ≒ 1.0 G` であれば重力センサが正常

### 3. ボタン入力確認

```bash
python test_button.py
```

- a/b/c/d キーを押下・離上すると現在押下中のボタンが画面に表示される

---

## 実験実施

### 単一被験者の標準実行

```bash
python main.py --subject_id S001
```

#### よく使うオプション

| オプション | 内容 |
| --- | --- |
| `--no_m5stack` | M5Stack なしで動作(動作確認用) |
| `--skip_practice` | 練習試行をスキップ |
| `--phase preliminary_1` | 予備実験1のみ実施 |
| `--phase preliminary_2` | 予備実験2のみ実施 |
| `--config <path>` | 別の設定ファイルを使用 |

### 実験中の操作

- `Space`: 教示・休憩画面を次に進める / 休憩を早送り
- `Esc`: 実験を中止(これまでのデータは保存される)
- `a/b/c/d`: 主観報告ボタン
  - **A (a)**: 振動(双方向に揺れる感じ)
  - **B (b)**: 方向性 +(一方向に流れる感じ)
  - **C (c)**: 方向性 −(B と反対方向)
  - **D (d)**: その他(該当なし、両方、判別不能等)

### 中断・再開

- `Esc` または例外で中断しても、`finally` ブロックで `save_all()` が呼ばれ
  ディスクに保存される
- 各試行終了時に `save_incremental()` が走るため、最悪でも 1 試行分のロスで済む
- 再開機能はないため、中断した場合は別 ID(例: `S001_part2`)で再実行を推奨

---

## データ出力

### 出力先

`<output_base_dir>/<subject_id>_<YYYYMMDD-HHMMSS>/` ディレクトリに集約。

- `output_base_dir` は `config.yaml` の `experiment.output_base_dir`(既定: `../data`)

### ファイル

| ファイル | 内容 |
| --- | --- |
| `metadata.yaml` | 被験者 ID、実験日時、試行ごとの条件 |
| `button_events.csv` | ボタン押下/離上(time_sec, button, event_type, trial_idx) |
| `accel_data.csv` | 加速度(time_sec, ax, ay, az) |
| `stimulus_events.csv` | 各フレームの提示情報(time_sec, view_idx, contrast_inverted, …) |
| `post_questionnaire.yaml` | 事後質問紙(実験者がコンソールで代理入力) |
| `config_snapshot.yaml` | 実験時の設定パラメータのスナップショット |

### 時刻同期

すべての時刻は **PsychoPy `core.getTime()` を起点(`time_origin = 0`)とする経過秒** に統一。
M5Stack のローカルクロック(`millis()`)も起動時に推定したオフセットで補正される。

---

## 解析

### 1. 単一被験者の基本解析

```bash
cd analysis
python analyze.py --subject_id S001 --data_base ../../data
```

出力(`./output/S001/` 配下):

- `holding_time_distribution.csv`
- `interpretation_distribution.csv` (条件別 A/B/C/D 確率)
- `tilt_timeseries.csv` (姿勢角 roll/pitch)
- `accel_features.csv` (試行別の振動 RMS、スペクトルピーク、低周波偏り)
- `accel_by_interpretation.csv` (押下区間別の加速度特徴量)
- `effect_size_function.csv` (刺激パラメータ × 効果量)

### 2. 可視化

```bash
python plot.py --subject_id S001 \
    --raw_data_dir ../../data/S001_<timestamp>/
```

生成図(`./output/S001/figures/`):

- `interpretation_distribution.png`
- `holding_time_hist.png`
- `accel_timeseries.png`
- `effect_size_function.png`
- `accel_by_interpretation.png`

### 3. 複数被験者の統計検定

```bash
python stats.py --subjects S001 S002 S003 S004 S005
```

出力(`./output/stats_report.json`):

- 混合効果モデル(`fraction ~ switch_period_ms + disparity_arcmin + C(four_stroke) + (1|subject)`)を各ボタンごと
- 4 ストローク × 方向性解釈の分割表 + χ² 検定
- 加速度の低周波偏りと 4 ストロークの関連(各軸の中央値・IQR)

> 被験者 5–10 名規模の予備実験では p 値より **効果量と信頼区間** を中心に解釈すること。

---

## 仕様書からの未確定事項(運用ノート)

仕様書 §9 で言及されている、実機合わせ・本実験前に決定すべき項目。

1. **リフレッシュレートの実測**
   - `main.py` 起動時に PsychoPy が実測した値を `[INFO]` で表示する
   - 大きくずれていたら `config.yaml` の `display.refresh_rate_hz` を更新
2. **M5Stack の機種・通信方式**
   - 既定は Core2 / Serial / 100 Hz
   - 機種を変える場合は `m5stack_imu.ino` の include を差し替え
   - WiFi で受信したい場合は別途 `m5stack_receiver.py` を拡張する設計
3. **4 ストローク運動錯視の実装方針**
   - 仕様書の推定案(コントラスト反転による 4 状態の時分割)で実装
   - `test_stimulus.py` で目視のサニティチェックを行うこと
   - 実装と先行研究との対応に疑問が出たら `stimulus.py` の
     `present_with_four_stroke()` 内のスケジュール定義を見直す
4. **ボタンコントローラ**
   - 既定はキーボード(a/b/c/d)
   - 物理ボタンを使うときは `input.py` の `ButtonInputHandler` を拡張
     (USB HID は PsychoPy iohub が対応)
5. **加速度の単位**
   - 既定は G(`m5stack_imu.ino` のコメント参照)
   - m/s² で送信したいときはスケッチ側で `9.80665` 倍する
   - 解析側は `analyze.py --accel_unit_mss` フラグで切替可
6. **被験者間バランス**
   - 条件提示順は被験者 ID から決定的に派生するため、被験者 ID を変えれば
     異なるカウンタバランスが得られる
   - 真のラテン方格カウンタバランスが必要なら別途実装

---

## 開発時のテスト履歴

- バンドパスノイズ: 512×512、3 cpd、BW=1 oct、seed=42 で
  ピーク周波数 ≒ 3.19 cpd、DC mean ≒ -0.0001、再現性 OK
- 4 ストローク順序制約: 5 名分の被験者 ID(S001-S005)で
  positive/positive、negative/negative の連続出現 0 件、
  全条件が均等に 3 回ずつ出現することを検証済

---
