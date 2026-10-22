/*
  ============================================
  SERVO & KEYPAD TEST - ParkEase IoT
  ============================================
*/

#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Keypad.h>
#include <Servo.h>

// LCD
LiquidCrystal_I2C lcd(0x27, 16, 2);

// Servo
const int SERVO_PIN = D8;
Servo gateServo;

// Keypad
const byte ROWS = 4;
const byte COLS = 4;

char keys[ROWS][COLS] = {
  {'1','2','3','A'},
  {'4','5','6','B'},
  {'7','8','9','C'},
  {'*','0','#','D'}
};

byte rowPins[ROWS] = {D0, D3, D4, D7};
byte colPins[COLS] = {D6, D5, 3, 1};  // D5 replaces D8 (GPIO15 has pull-down issue)

Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

String inputLine = "";

void setup() {
  Wire.begin();
  lcd.init();
  lcd.backlight();
  
  gateServo.attach(SERVO_PIN);
  
  lcd.setCursor(0, 0);
  lcd.print("Servo Test v1");
  lcd.setCursor(0, 1);
  lcd.print("Enter angle + #");
  delay(2000);
  lcd.clear();
  
  updateDisplay("Target Angle:", "");
}

void updateDisplay(String line1, String line2) {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(line1);
  lcd.setCursor(0, 1);
  lcd.print(line2);
}

void loop() {
  char key = keypad.getKey();

  if (key) {
    if (key >= '0' && key <= '9') {
      // Append digit to input (max 3 digits)
      if (inputLine.length() < 3) {
        inputLine += key;
        updateDisplay("Target Angle:", inputLine);
      }
    } 
    else if (key == '*') {
      // Clear input
      inputLine = "";
      updateDisplay("Target Angle:", "Cleared");
      delay(500);
      updateDisplay("Target Angle:", inputLine);
    } 
    else if (key == '#') {
      // Execute command
      if (inputLine.length() > 0) {
        int angle = inputLine.toInt();
        if (angle >= 0 && angle <= 180) {
          int reversed_angle = 180 - angle;
          gateServo.write(reversed_angle);
          updateDisplay("Moving servo to:", String(angle) + " (Rev: " + String(reversed_angle) + ")");
          delay(1500);
        } else {
          updateDisplay("Error:", "0-180 only!");
          delay(1500);
        }
        inputLine = "";
        updateDisplay("Target Angle:", inputLine);
      }
    }
  }
}
