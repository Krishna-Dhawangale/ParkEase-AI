# ParkEase AI IoT Gate Prototype Wiring Guide

This document explains how to wire the NodeMCU ESP8266 to the required hardware components for the ParkEase AI miniature parking gate prototype.

## Required Components
1. **NodeMCU ESP8266** (Microcontroller)
2. **16x2 LCD Display** with I2C Module
3. **4x4 Matrix Keypad**
4. **Servo Motor** (e.g., SG90 for the gate barrier)
5. **Breadboard & Jumper Wires**
6. **USB Power Supply**

---

## 1. I2C LCD Display
The LCD module requires 4 pins to communicate over I2C.

| LCD I2C Pin | NodeMCU Pin | Description |
| :--- | :--- | :--- |
| **GND** | **GND** | Ground |
| **VCC** | **VIN or 5V** | Power (LCDs usually need 5V, check your specific module. VIN is 5V if powered via USB) |
| **SDA** | **D2 (GPIO4)** | I2C Data |
| **SCL** | **D1 (GPIO5)** | I2C Clock |

---

## 2. Servo Motor (Gate)
The Servo Motor has 3 wires (usually Brown, Red, Orange).

| Servo Wire Color | NodeMCU Pin | Description |
| :--- | :--- | :--- |
| **Brown / Black** | **GND** | Ground |
| **Red** | **3V3 or VIN** | Power (SG90 can run on 3.3V or 5V. 5V provides better torque) |
| **Orange / Yellow** | **D8 (GPIO15)** | PWM Control Signal |

---

## 3. 4x4 Matrix Keypad
The keypad has 8 pins. When looking at the keypad from the front (keys facing you), the pins from left to right are Rows 1-4, then Columns 1-4.

*Note: In the code we use D0, D1, D2, D3 for Rows, and D4, D5, D6, D7 for Columns. However, NodeMCU pins can be tricky (e.g. D0 has no PWM, D3 is tied to flash, D4 is tied to LED). If you experience booting issues, disconnect the keypad during boot, or remap the pins in the code.*

| Keypad Pin (Left to Right) | NodeMCU Pin | Description |
| :--- | :--- | :--- |
| **Pin 1 (Row 1)** | **D0 (GPIO16)** | Row 1 |
| **Pin 2 (Row 2)** | **D1 (GPIO5)** | Row 2 *(Shared with SCL, you must remap Keypad Row 2 in code if I2C fails!)* |
| **Pin 3 (Row 3)** | **D2 (GPIO4)** | Row 3 *(Shared with SDA, you must remap Keypad Row 3 in code if I2C fails!)* |
| **Pin 4 (Row 4)** | **D3 (GPIO0)** | Row 4 |
| **Pin 5 (Col 1)** | **D4 (GPIO2)** | Column 1 |
| **Pin 6 (Col 2)** | **D5 (GPIO14)** | Column 2 |
| **Pin 7 (Col 3)** | **D6 (GPIO12)** | Column 3 |
| **Pin 8 (Col 4)** | **D7 (GPIO13)** | Column 4 |

### **Important Pin Conflict Warning:**
NodeMCU ESP8266 has limited pins. The default I2C pins are D1 and D2. In the `iot_gate_prototype.ino` code, we mapped the Keypad to D0-D7. This creates a conflict on D1 and D2!

**Fix:** You should remap the Keypad rows to other available pins (like `D3`, `D4`, `D5`, `D6`, `D7`, `RX`, `TX`).
For example, change the Keypad pins in `iot_gate_prototype.ino` to:
```cpp
byte rowPins[ROWS] = {D5, D6, D7, D0}; // Avoid D1, D2 (I2C) and D8 (Servo)
byte colPins[COLS] = {D3, D4, RX, TX}; 
```
*Make sure to update your physical wiring to match whatever pins you declare in the code!*

---

## 4. Software Setup

1. **Install Arduino IDE**.
2. **Install ESP8266 Board**: Go to Preferences, add `http://arduino.esp8266.com/stable/package_esp8266com_index.json`, then install from Boards Manager.
3. **Install Libraries**: 
   - `LiquidCrystal I2C` by Frank de Brabander
   - `Keypad` by Mark Stanley, Alexander Brevig
   - `ArduinoJson` by Benoit Blanchon
4. **Update Wi-Fi**: Open `iot_gate_prototype.ino` and replace `"YOUR_WIFI_SSID"` and `"YOUR_WIFI_PASSWORD"`.
5. **Update Backend IP**: Change `192.168.1.X` to the local IPv4 address of the computer running your FastAPI backend. Ensure your computer and NodeMCU are on the same Wi-Fi network.
6. **Upload**: Select your NodeMCU board, choose the correct COM port, and upload the code!
