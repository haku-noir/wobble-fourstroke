/*
 * m5stack_imu.ino
 * ─────────────────────────────────────────────
 * 首下装着 IMU からの加速度データをシリアル送信する。
 *
 * 動作:
 *   1. 起動時に IMU を初期化、シリアルを 115200 bps で開始
 *   2. 100 Hz(10 ms 周期)で加速度を取得
 *   3. シリアルに "<timestamp_ms>,<ax>,<ay>,<az>\n" 形式で送信
 *
 * ホスト PC 側(m5stack_receiver.py)で、起動直後の数サンプルから
 * M5Stack ローカル時計 vs PC 時計のオフセットを推定し、共通タイムベースに
 * 変換して保存する。
 *
 * 機種ごとの注意:
 *   - M5Stack Core (M5Stack)   : MPU6886/MPU9250(機体ロット依存)、単位 G
 *   - M5Stack Core2            : MPU6886、単位 G
 *   - M5StickC / StickC Plus   : MPU6886/SH200Q
 *   - ATOM Matrix / Lite       : MPU6886
 *
 * 単位を m/s^2 で送信したい場合は ax,ay,az をそれぞれ 9.80665 倍する。
 * 本スケッチでは G 単位のまま送信する(コメントで明示)。
 * ───────────────────────────────────────────── */

#include <M5Core2.h>   // 機種に応じて: <M5Stack.h>, <M5StickCPlus.h>, <M5Atom.h> + Wire.h など

constexpr unsigned long SAMPLING_PERIOD_MS = 10;  // 100 Hz
constexpr unsigned long SERIAL_BAUDRATE    = 115200;

unsigned long next_sample_time = 0;

void setup() {
    M5.begin();
    M5.IMU.Init();
    Serial.begin(SERIAL_BAUDRATE);

    // 起動メッセージ(ホスト側ではコメント行扱い)
    Serial.println("# M5Stack IMU started, 100Hz, units=G");

    // 簡易表示(機種により省略可)
    M5.Lcd.fillScreen(BLACK);
    M5.Lcd.setTextColor(WHITE);
    M5.Lcd.setTextSize(2);
    M5.Lcd.setCursor(10, 10);
    M5.Lcd.println("IMU streaming...");

    next_sample_time = millis();
}

void loop() {
    unsigned long now = millis();
    if ((long)(now - next_sample_time) < 0) {
        return;  // まだ次のサンプル時刻に達していない
    }
    next_sample_time += SAMPLING_PERIOD_MS;

    float ax, ay, az;
    M5.IMU.getAccelData(&ax, &ay, &az);

    // フォーマット: "<ms>,<ax>,<ay>,<az>\n"
    // 浮動小数は 6 桁精度で送信
    Serial.printf("%lu,%.6f,%.6f,%.6f\n", now, ax, ay, az);
}
