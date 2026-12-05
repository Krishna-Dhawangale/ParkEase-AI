#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Keypad.h>
#include <Servo.h>
#include <ArduinoJson.h>

// ==========================================
// CONFIGURATION
// ==========================================

// Wi-Fi Credentials
const char* ssid = "ESP32test";
const char* password = "esptest123";

// Backend API URL (Updated to this PC's current Wi-Fi IPv4 address)
const char* backend_url = "http://10.33.81.64:8000/api/v1/iot/verify";

// Facility Settings
const String FACILITY_API_NAME = "amazon";       // Must match backend exactly
const String FACILITY_DISPLAY_NAME = "Amazon";    // Short name for LCD
const String FACILITY_PASSWORD = "1234";          // Sent automatically, user doesn't enter this

// ==========================================
// HARDWARE PINS
// ==========================================

// Servo Motor
const int SERVO_PIN = D8;  // Moved from D5 (D8's pull-down is fine for servo output)
Servo gateServo;
const int GATE_CLOSED_ANGLE = 0;
const int GATE_OPEN_ANGLE = 90;

// LCD Display (I2C address 0x27, 16 columns and 2 rows)
LiquidCrystal_I2C lcd(0x27, 16, 2);

// 4x4 Matrix Keypad
const byte ROWS = 4;
const byte COLS = 4;
char keys[ROWS][COLS] = {
  {'1','2','3','A'},
  {'4','5','6','B'},
  {'7','8','9','C'},
  {'*','0','#','D'}
};
// Pin wiring:
byte rowPins[ROWS] = {D0, D3, D4, D7};
byte colPins[COLS] = {D6, D5, 3, 1}; // D5 replaces D8 (GPIO15 pull-down issue). 3=RX, 1=TX

Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

// ==========================================
// CUSTOM LCD CHARACTERS
// ==========================================
byte checkMark[8] = {
  0b00000, 0b00001, 0b00011, 0b10110,
  0b11100, 0b01000, 0b00000, 0b00000
};

byte crossMark[8] = {
  0b00000, 0b10001, 0b01010, 0b00100,
  0b01010, 0b10001, 0b00000, 0b00000
};

byte carIcon[8] = {
  0b00000, 0b00000, 0b01110, 0b11111,
  0b11111, 0b01010, 0b00000, 0b00000
};

byte gateOpen[8] = {
  0b11111, 0b10001, 0b10001, 0b10001,
  0b00000, 0b00000, 0b00000, 0b00000
};

byte gateClosed[8] = {
  0b11111, 0b10001, 0b10001, 0b10001,
  0b10001, 0b10001, 0b10001, 0b11111
};

byte arrowRight[8] = {
  0b00000, 0b00100, 0b00110, 0b11111,
  0b11111, 0b00110, 0b00100, 0b00000
};

// ==========================================
// STATE MACHINE
// ==========================================
enum State {
  STATE_WELCOME,
  STATE_ENTER_OTP,
  STATE_VERIFYING,
  STATE_GATE_OPEN,
  STATE_RESULT
};

State currentState = STATE_WELCOME;
String inputBuffer = "";
unsigned long lastAnimTime = 0;
int animFrame = 0;

// ==========================================
// SETUP
// ==========================================
void setup() {
  delay(100);
  Wire.begin();
  lcd.init();
  lcd.backlight();

  // Register custom characters
  lcd.createChar(0, checkMark);
  lcd.createChar(1, crossMark);
  lcd.createChar(2, carIcon);
  lcd.createChar(3, gateOpen);
  lcd.createChar(4, gateClosed);
  lcd.createChar(5, arrowRight);

  // Initialize Servo
  gateServo.attach(SERVO_PIN);
  gateServo.write(GATE_CLOSED_ANGLE);

  // Connect to Wi-Fi
  connectWiFi();

  // Show welcome screen
  showWelcomeAnimation();
}

// ==========================================
// MAIN LOOP
// ==========================================
void loop() {
  char key = keypad.getKey();

  if (key) {
    handleKeypress(key);
  }

  // Blink "Press A" text on welcome screen
  if (currentState == STATE_WELCOME) {
    unsigned long now = millis();
    if (now - lastAnimTime > 700) {
      lastAnimTime = now;
      animFrame = !animFrame;
      lcd.setCursor(0, 1);
      if (animFrame) {
        lcd.print(" Press A ");
        lcd.write(5); // arrow
        lcd.print(" Start");
      } else {
        lcd.print("                ");
      }
    }
  }
}

// ==========================================
// WI-FI CONNECTION
// ==========================================
void connectWiFi() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Connecting WiFi");
  WiFi.begin(ssid, password);

  int dotCount = 0;
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    lcd.setCursor(dotCount % 16, 1);
    lcd.print(".");
    dotCount++;
    if (dotCount > 16) {
      lcd.setCursor(0, 1);
      lcd.print("                ");
      dotCount = 0;
    }
  }

  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.write(0); // checkmark
  lcd.print(" WiFi Connected!");
  delay(1500);
}

// ==========================================
// WELCOME SCREEN ANIMATION
// ==========================================
void showWelcomeAnimation() {
  currentState = STATE_WELCOME;
  inputBuffer = "";
  lcd.clear();

  // Typing effect: "Welcome to"
  String line1 = "  Welcome to";
  for (unsigned int i = 0; i < line1.length(); i++) {
    lcd.setCursor(i, 0);
    lcd.print(line1[i]);
    delay(70);
  }
  delay(300);

  // Typing effect: facility name (centered)
  String line2 = FACILITY_DISPLAY_NAME + " Parking";
  int startCol = max(0, (16 - (int)line2.length()) / 2);
  for (unsigned int i = 0; i < line2.length(); i++) {
    lcd.setCursor(startCol + i, 1);
    lcd.print(line2[i]);
    delay(70);
  }
  delay(2000);

  // Wipe transition
  for (int i = 0; i < 16; i++) {
    lcd.setCursor(i, 0);
    lcd.print(" ");
    lcd.setCursor(i, 1);
    lcd.print(" ");
    delay(25);
  }
  delay(200);

  // Show gate terminal screen
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.write(4); // gate icon
  lcd.print(" Gate Terminal");

  // "Press A" will blink via loop()
  lastAnimTime = millis();
  animFrame = 0;
}

// ==========================================
// KEYPRESS HANDLER
// ==========================================
void handleKeypress(char key) {
  // Ignore input during verification, gate open, or result display
  if (currentState == STATE_VERIFYING || currentState == STATE_GATE_OPEN || currentState == STATE_RESULT) {
    return;
  }

  // WELCOME STATE: only A to proceed
  if (currentState == STATE_WELCOME) {
    if (key == 'A') {
      transitionToOTP();
    }
    return;
  }

  // OTP ENTRY STATE
  if (currentState == STATE_ENTER_OTP) {
    // C or * = Clear input
    if (key == 'C' || key == '*') {
      inputBuffer = "";
      updateOTPDisplay();
      return;
    }

    // B = Go back to welcome
    if (key == 'B') {
      showWelcomeAnimation();
      return;
    }

    // D or # = Submit OTP
    if (key == 'D' || key == '#') {
      if (inputBuffer.length() >= 4) {
        verifyOTP();
      } else {
        // Flash hint if OTP too short
        lcd.setCursor(0, 0);
        lcd.print("Min 4 digits!   ");
        delay(1000);
        lcd.setCursor(0, 0);
        lcd.print("Enter Gate OTP: ");
      }
      return;
    }

    // Add digit (max 6 digits)
    if (key >= '0' && key <= '9') {
      if (inputBuffer.length() < 6) {
        inputBuffer += key;
        updateOTPDisplay();
      }
    }
  }
}

// ==========================================
// TRANSITION TO OTP ENTRY
// ==========================================
void transitionToOTP() {
  // Slide-in wipe effect
  for (int i = 15; i >= 0; i--) {
    lcd.setCursor(i, 0);
    lcd.print("\xFF"); // full block
    lcd.setCursor(i, 1);
    lcd.print("\xFF");
    delay(25);
  }
  delay(150);

  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("  Welcome! ");
  lcd.write(2); // car icon
  delay(1200);

  // Clear and show OTP prompt
  lcd.clear();
  currentState = STATE_ENTER_OTP;
  inputBuffer = "";

  lcd.setCursor(0, 0);
  lcd.print("Enter Gate OTP:");
  lcd.setCursor(0, 1);
  lcd.print("_ _ _ _");
}

// ==========================================
// UPDATE OTP DISPLAY (spaced digits + cursor)
// ==========================================
void updateOTPDisplay() {
  lcd.setCursor(0, 1);
  lcd.print("                "); // clear line
  lcd.setCursor(0, 1);

  for (unsigned int i = 0; i < inputBuffer.length(); i++) {
    lcd.print(inputBuffer[i]);
    lcd.print(" ");
  }
  // Show remaining placeholders
  unsigned int remaining = 4 - inputBuffer.length();
  if (inputBuffer.length() < 4) {
    for (unsigned int i = 0; i < remaining; i++) {
      lcd.print("_ ");
    }
  }
}

// ==========================================
// VERIFY OTP VIA BACKEND API
// ==========================================
void verifyOTP() {
  currentState = STATE_VERIFYING;

  // Show loading animation
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("  Verifying OTP");

  // Animated loading bar on line 2
  for (int i = 0; i < 16; i++) {
    lcd.setCursor(i, 1);
    lcd.print("\xFF");
    delay(40);
  }

  // Make API call
  if (WiFi.status() != WL_CONNECTED) {
    showDeniedMessage("No WiFi");
    return;
  }

  WiFiClient client;
  HTTPClient http;

  http.begin(client, backend_url);
  http.addHeader("Content-Type", "application/json");
  http.setTimeout(8000);

  // Build JSON payload (password sent automatically)
  StaticJsonDocument<200> doc;
  doc["facility_name"] = FACILITY_API_NAME;
  doc["password"] = FACILITY_PASSWORD;
  doc["otp"] = inputBuffer;

  String requestBody;
  serializeJson(doc, requestBody);

  int httpResponseCode = http.POST(requestBody);

  if (httpResponseCode > 0) {
    String response = http.getString();

    StaticJsonDocument<384> respDoc;
    DeserializationError error = deserializeJson(respDoc, response);

    if (!error) {
      bool success = respDoc["success"];
      const char* message = respDoc["message"];
      const char* action = respDoc["action"];
      const char* mode = respDoc["mode"] | "ENTRY";

      if (success && String(action) == "OPEN_GATE") {
        openGateSequence(mode);
      } else {
        showDeniedMessage(message);
      }
    } else {
      showDeniedMessage("System Error");
    }
  } else {
    showDeniedMessage("API Offline");
  }
  http.end();
}

// ==========================================
// GATE OPEN SEQUENCE (SUCCESS)
// ==========================================
void openGateSequence(const char* mode) {
  currentState = STATE_GATE_OPEN;

  // Success flash
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.write(0); // checkmark
  if (mode && String(mode) == "EXIT") {
    lcd.print(" Exit Verified!");
  } else {
    lcd.print(" Entry Verified");
  }
  lcd.setCursor(0, 1);
  lcd.print(" Access Granted ");
  delay(1500);

  // Gate opening with progress bar
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.write(3); // gate open icon
  lcd.print(" Gate Opening..");
  gateServo.write(GATE_OPEN_ANGLE);

  for (int i = 0; i < 16; i++) {
    lcd.setCursor(i, 1);
    lcd.print("\xFF");
    delay(90);
  }

  // Welcome message while gate is open
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("  ");
  lcd.write(0); // checkmark
  lcd.print(" Welcome! ");
  lcd.write(0);
  lcd.setCursor(0, 1);
  lcd.print("  Drive Safely  ");
  delay(5000);

  // Gate closing
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.write(4); // gate closed icon
  lcd.print(" Gate Closing..");
  gateServo.write(GATE_CLOSED_ANGLE);

  // Reverse progress bar
  for (int i = 15; i >= 0; i--) {
    lcd.setCursor(i, 1);
    lcd.print("\xFF");
    delay(60);
  }
  delay(300);
  // Wipe away
  for (int i = 0; i < 16; i++) {
    lcd.setCursor(i, 1);
    lcd.print(" ");
    delay(30);
  }
  delay(1000);

  // Return to welcome
  showWelcomeAnimation();
}

// ==========================================
// DENIED / ERROR MESSAGES
// ==========================================
void showDeniedMessage(const char* message) {
  currentState = STATE_RESULT;
  lcd.clear();

  String msg = String(message);

  if (msg == "Invalid OTP") {
    lcd.setCursor(0, 0);
    lcd.write(1); // X
    lcd.print(" Invalid OTP!");
    lcd.setCursor(0, 1);
    lcd.print(" Access Denied  ");

  } else if (msg == "Booking Expired") {
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" Booking Expired");
    lcd.setCursor(0, 1);
    lcd.print("  Book Again!   ");

  } else if (msg.startsWith("Starts")) {
    // e.g. "Starts 10:00 AM"
    lcd.setCursor(0, 0);
    lcd.print("  Too Early!    ");
    lcd.setCursor(0, 1);
    // Show "Starts 10:00 AM" or similar
    int pad = max(0, (16 - (int)msg.length()) / 2);
    for (int i = 0; i < pad; i++) lcd.print(" ");
    lcd.print(msg);

  } else if (msg == "OTP Already Used") {
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" OTP Used!");
    lcd.setCursor(0, 1);
    lcd.print("Already Entered ");

  } else if (msg == "Invalid Facility") {
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" Wrong Facility");
    lcd.setCursor(0, 1);
    lcd.print("Check Your Pass ");

  } else if (msg == "Invalid Booking") {
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" Invalid Booking");
    lcd.setCursor(0, 1);
    lcd.print(" Access Denied  ");

  } else if (msg == "Invalid Password") {
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" Auth Failed");
    lcd.setCursor(0, 1);
    lcd.print(" Contact Admin  ");

  } else if (msg.startsWith("Pay Rs.")) {
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" Overstay Due! ");
    lcd.setCursor(0, 1);
    String line2 = msg + " in App";
    if (line2.length() > 16) {
      line2 = line2.substring(0, 16);
    }
    lcd.print(line2);

  } else {
    // Generic: API Offline, No WiFi, System Error
    lcd.setCursor(0, 0);
    lcd.write(1);
    lcd.print(" ");
    lcd.print(msg);
    lcd.setCursor(0, 1);
    lcd.print(" Access Denied  ");
  }

  delay(3500);

  // Return to welcome
  showWelcomeAnimation();
}
