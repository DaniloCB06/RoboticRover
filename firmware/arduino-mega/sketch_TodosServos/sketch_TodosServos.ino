// Integrated Mega 2560 firmware: RR2, DRV8833, NXT encoders and four joints.
#include <Arduino.h>
#include <Servo.h>
#include "rover_integrated.h"
#if !defined(__AVR_ATmega2560__)
#error Este firmware requer Arduino Mega 2560
#endif

const uint8_t MOTOR_PINS[4]={5,6,11,10};
const uint8_t ENC_A[2]={2,3}, ENC_B[2]={4,7};
const uint8_t SERVO_PINS[2]={12,8}, AX_IDS[2]={1,4};
volatile int32_t encoder[2]={0,0};
integrated::Controller controller;
Servo conventional[2];
int lastPWM[2]={-999,-999}, lastAngle[4]={-999,-999,-999,-999};
uint32_t lastAXSend[2]={0,0};
char input[integrated::MAX_FRAME], axInput[100];
uint8_t inputLength=0, axLength=0;
bool dropping=false, axDropping=false;
uint32_t inputStarted=0;

void sendFrame(const char *op, int32_t a, int32_t b) {
  if (!controller.session) return;
  integrated::Frame frame={controller.session,controller.sequence,"",a,b,0};
  strncpy(frame.op,op,8);
  char out[integrated::MAX_FRAME]; integrated::encode(out,frame); Serial.print(out);
}
void motor(uint8_t index, int pwm) {
  uint8_t a=MOTOR_PINS[index*2], b=MOTOR_PINS[index*2+1];
  analogWrite(a,0); analogWrite(b,0);
  if (pwm>0) analogWrite(a,pwm);
  else if (pwm<0) {
    if (index==1) { digitalWrite(b,HIGH); analogWrite(a,255+pwm); }
    else analogWrite(b,-pwm);
  }
}
void applyOutputs(bool force) {
  uint32_t now=millis();
  for (uint8_t i=0;i<2;++i) {
    int pwm=(int)controller.wheel[i];
    if (force || pwm!=lastPWM[i]) { motor(i,pwm); lastPWM[i]=pwm; }
  }
  for (uint8_t i=0;i<4;++i) {
    if (controller.angle[i]<0) continue;
    int angle=(int)controller.angle[i];
    if (i<2) {
      int degrees=(angle+5)/10;
      if (!conventional[i].attached()) {
        conventional[i].write(degrees); conventional[i].attach(SERVO_PINS[i]);
      } else if (degrees!=(lastAngle[i]+5)/10) conventional[i].write(degrees);
      lastAngle[i]=angle;
    } else if (force || (angle!=lastAngle[i] && (uint32_t)(now-lastAXSend[i-2])>=50)) {
      // Only send movement when a new commanded position exists. Feedback alone
      // initializes the reference and must not generate movement on boot.
      if (angle!=lastAngle[i] && lastAngle[i]!=-999) {
        int raw=(angle*1023L+1500)/3000;
        Serial1.print("SET "); Serial1.print(AX_IDS[i-2]); Serial1.print(' '); Serial1.println(raw);
      }
      lastAngle[i]=angle; lastAXSend[i-2]=now;
    }
  }
}
void readArbotix() {
  for (uint8_t budget=0; budget<64 && Serial1.available(); ++budget) {
    char c=Serial1.read();
    if (c=='\n') {
      if (!axDropping && axLength) {
        axInput[axLength]=0;
        int id,pos,vel,load,voltage,temp;
        if (sscanf(axInput,"DATA %d %d %d %d %d %d",&id,&pos,&vel,&load,&voltage,&temp)==6 && pos>=0 && pos<=1023 && (id==1 || id==4)) {
          uint8_t joint=id==1 ? 2 : 3;
          bool unknown=controller.angle[joint]<0;
          controller.feedback(joint,(pos*3000L+511)/1023,millis());
          if (unknown || !controller.lease) lastAngle[joint]=(int)controller.angle[joint];
          sendFrame("AXPOS",joint+1,pos);
        }
      }
      axLength=0; axDropping=false;
    } else if (c!='\r' && !axDropping) {
      if (axLength>=sizeof(axInput)-1 || c<32 || c>126) { axLength=0; axDropping=true; }
      else axInput[axLength++]=c;
    }
  }
}
void sendState() {
  int32_t left,right;
  noInterrupts(); left=encoder[0]; right=encoder[1]; interrupts();
  sendFrame("ENC",left,right);
  sendFrame("PWM",(int)controller.wheel[0],(int)controller.wheel[1]);
  for (uint8_t i=0;i<4;++i) sendFrame("ANGLE",i+1,(int)controller.angle[i]);
  Serial1.println("GET 1"); Serial1.println("GET 4");
}
void encoder1() { encoder[0]+=(digitalRead(ENC_A[0])==digitalRead(ENC_B[0])) ? 1 : -1; }
void encoder2() { encoder[1]+=(digitalRead(ENC_A[1])==digitalRead(ENC_B[1])) ? 1 : -1; }
void setup() {
  for (uint8_t i=0;i<4;++i) { digitalWrite(MOTOR_PINS[i],LOW); pinMode(MOTOR_PINS[i],OUTPUT); }
  for (uint8_t i=0;i<2;++i) { pinMode(ENC_A[i],INPUT); pinMode(ENC_B[i],INPUT); }
  attachInterrupt(digitalPinToInterrupt(ENC_A[0]),encoder1,CHANGE);
  attachInterrupt(digitalPinToInterrupt(ENC_A[1]),encoder2,CHANGE);
  controller.stop(millis()); applyOutputs(true);
  Serial.begin(115200); Serial1.begin(57600);
  // No conventional servo attaches and no AX-12 position is sent at boot.
}
void loop() {
  if (controller.tick(millis())) applyOutputs(false);
  if (inputLength && (uint32_t)(millis()-inputStarted)>=100) {
    inputLength=0; dropping=true; controller.stop(millis()); applyOutputs(true);
  }
  for (uint8_t budget=0; budget<64 && Serial.available(); ++budget) {
    char c=Serial.read();
    if (c=='\n') {
      if (!dropping && inputLength) {
        input[inputLength]=0; integrated::Frame frame;
        if (integrated::decode(input,frame)) {
          integrated::Frame reply=controller.process(frame,millis());
          bool stopping=!strcmp(frame.op,"STOP") || !strcmp(frame.op,"DISARM") || !strcmp(frame.op,"HELLO") || !strcmp(reply.op,"NACK");
          applyOutputs(stopping);
          char out[integrated::MAX_FRAME]; integrated::encode(out,reply); Serial.print(out);
          if (!strcmp(reply.op,"ACK") && !strcmp(frame.op,"STATE")) sendState();
        } else { controller.stop(millis()); applyOutputs(true); }
      }
      inputLength=0; dropping=false;
    } else if (!dropping) {
      if (inputLength==sizeof(input)-1 || c<32 || c>126) {
        inputLength=0; dropping=true; controller.stop(millis()); applyOutputs(true);
      } else { if (!inputLength) inputStarted=millis(); input[inputLength++]=c; }
    }
  }
  readArbotix();
}
