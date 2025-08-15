#include <DmxSimple.h>

#define DMX_TX_PIN 3  // DMX output pin

int state = 0;
int ch = 0;
int val = 0;

void setup() {
  Serial.begin(9600);
  DmxSimple.usePin(DMX_TX_PIN);
}

void loop() {
  if (Serial.available()) {
    int incoming = Serial.read();

    if (state == 0) {
      ch = incoming;
      state = 1;
    } else {
      val = incoming;
      DmxSimple.write(ch, val);
      state = 0;
    }
  }
}