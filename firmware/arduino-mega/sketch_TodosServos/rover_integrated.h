#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// RR2 retains RR1's CRC framing, with a distinct version for the integrated firmware.
namespace integrated {
const uint8_t MAX_FRAME = 128;
const int MAX_PWM = 255;
const int MAX_ANGLE[4] = {1800, 1800, 3000, 3000}; // tenths of a degree
struct Frame { uint32_t session, sequence; char op[9]; int32_t a, b, ttl; };
inline uint16_t crc16(const char *data, size_t n) {
  uint16_t crc = 0xFFFF;
  for (size_t i=0; i<n; ++i) {
    crc ^= (uint16_t)(uint8_t)data[i] << 8;
    for (uint8_t j=0; j<8; ++j) crc = crc & 0x8000 ? (crc << 1) ^ 0x1021 : crc << 1;
  }
  return crc;
}
inline bool number(const char *s, int base, bool sign, int64_t low, int64_t high, int64_t &out) {
  if (!*s) return false;
  const char *p=s;
  if (sign && *p=='-') ++p;
  if (!*p) return false;
  uint64_t v=0;
  for (; *p; ++p) {
    int d=(*p>='0' && *p<='9') ? *p-'0' : (*p>='A' && *p<='F') ? *p-'A'+10 : (*p>='a' && *p<='f') ? *p-'a'+10 : 99;
    if (d>=base) return false;
    v=v*base+d;
    if (v>0xFFFFFFFFULL) return false;
  }
  out=*s=='-' ? -(int64_t)v : (int64_t)v;
  return out>=low && out<=high;
}
inline bool decode(char *line, Frame &f) {
  char *last=strrchr(line,'|'); int64_t value;
  if (!last || strlen(last+1)!=4 || !number(last+1,16,false,0,65535,value) || crc16(line,last-line)!=value) return false;
  *last=0;
  char *p[7]; p[0]=line; uint8_t count=1;
  for (char *s=line; *s; ++s) if (*s=='|') { if (count==7) return false; *s=0; p[count++]=s+1; }
  if (count!=7 || strcmp(p[0],"RR2") || strlen(p[1])!=8 || !*p[3] || strlen(p[3])>8) return false;
  if (!number(p[1],16,false,1,0xFFFFFFFFLL,value)) return false; f.session=value;
  if (!number(p[2],10,false,1,0xFFFFFFFFLL,value)) return false; f.sequence=value;
  strcpy(f.op,p[3]);
  if (!number(p[4],10,true,-2147483647LL,2147483647LL,value)) return false; f.a=value;
  if (!number(p[5],10,true,-2147483647LL,2147483647LL,value)) return false; f.b=value;
  if (!number(p[6],10,false,0,500,value)) return false; f.ttl=value;
  return true;
}
inline void encode(char *out, const Frame &f) {
  int n=snprintf(out,MAX_FRAME,"RR2|%08lX|%lu|%s|%ld|%ld|%ld",(unsigned long)f.session,
    (unsigned long)f.sequence,f.op,(long)f.a,(long)f.b,(long)f.ttl);
  snprintf(out+n,MAX_FRAME-n,"|%04X\n",crc16(out,n));
}
inline float toward(float value, float goal, float step) {
  if (value<goal) return value+step>goal ? goal : value+step;
  return value-step<goal ? goal : value-step;
}

class Controller {
 public:
  uint32_t session=0, sequence=0, lastMotion=0, lease=0, lastTick=0;
  bool armed=false;
  bool wheelPending=false;
  uint32_t wheelChangeAt=0;
  float wheel[2]={0,0}; int target[2]={0,0};
  float angle[4]={-1,-1,-1,-1}, goal[4]={-1,-1,-1,-1};
  int servoRate[4]={360,360,360,360}; // tenths of a degree per second
  uint32_t feedbackAt[4]={0,0,0,0}; bool feedbackKnown[4]={false,false,false,false};
  void stop(uint32_t now=0) { wheelChangeAt=now; armed=false; lease=0; wheelPending=false; wheel[0]=wheel[1]=0; target[0]=target[1]=0;
    for (uint8_t i=0;i<4;++i) goal[i]=angle[i]; }
  void feedback(uint8_t joint, int value, uint32_t now) {
    feedbackAt[joint]=now; feedbackKnown[joint]=true;
    if (angle[joint]<0 || !lease) angle[joint]=goal[joint]=value;
  }
  bool tick(uint32_t now) {
    if (lease && (uint32_t)(now-lastMotion)>=lease) { stop(now); lastTick=now; return true; }
    bool wheelsChanged=false;
    if (wheelPending && (uint32_t)(now-wheelChangeAt)>=50) {
      wheel[0]=target[0]; wheel[1]=target[1]; wheelPending=false; wheelsChanged=true;
    }
    uint32_t elapsed=now-lastTick;
    if (elapsed<20) return wheelsChanged;
    lastTick=now;
    float dt=(elapsed>50 ? 50 : elapsed)/1000.0f; // never catch up with a large jump
    if (lease) for (uint8_t i=0;i<4;++i) if (angle[i]>=0) angle[i]=toward(angle[i],goal[i],servoRate[i]*dt);
    return true;
  }
  Frame process(const Frame &f, uint32_t now) {
    tick(now);
    Frame reply={f.session,f.sequence,"NACK",1,0,0};
    bool stopping=!strcmp(f.op,"STOP") || !strcmp(f.op,"DISARM");
    if (stopping) stop(now);
    if (!strcmp(f.op,"HELLO") && !f.a && !f.b && !f.ttl) {
      stop(now); session=f.session; sequence=f.sequence; reply.a=1;
    } else {
      if (f.session!=session || f.sequence<=sequence) { reply.b=armed; return reply; }
      sequence=f.sequence;
      if (!strcmp(f.op,"ARM") && !f.a && !f.b && !f.ttl) { stop(now); armed=true; reply.a=2; }
      else if (!strcmp(f.op,"WHEELS") && armed && f.a>=-MAX_PWM && f.a<=MAX_PWM && f.b>=-MAX_PWM && f.b<=MAX_PWM && f.ttl>0) {
        // Both references change in the same update, with no acceleration ramp.
        // Only direction reversal keeps a short zero-output interval.
        bool reversing=wheel[0]*f.a<0 || wheel[1]*f.b<0;
        if (reversing) {
          wheel[0]=wheel[1]=0; wheelChangeAt=now; wheelPending=true;
        }
        target[0]=f.a; target[1]=f.b; lastMotion=now; lease=f.ttl; reply.a=3;
        if (!f.a && !f.b) { wheel[0]=wheel[1]=0; wheelPending=false; }
        else if (!wheelPending) { wheel[0]=target[0]; wheel[1]=target[1]; }
      } else if (stopping) reply.a=!strcmp(f.op,"STOP") ? 4 : 5;
      // Revision 4: full-range PWM applied directly to both wheels, without a ramp.
      else if (!strcmp(f.op,"CAPS") && !f.a && !f.b && !f.ttl) { reply.a=6; reply.ttl=4; }
      else if (!strcmp(f.op,"STATE") && !f.a && !f.b && !f.ttl) reply.a=8;
      else if (!strcmp(f.op,"SRATE") && f.a>=1 && f.a<=4 && f.b>=1 && f.b<=900 && !f.ttl) {
        servoRate[f.a-1]=f.b; reply.a=9;
      } else if ((!strcmp(f.op,"SERVO") || !strcmp(f.op,"SINIT")) && f.a>=1 && f.a<=4 && f.b>=0 && f.b<=MAX_ANGLE[f.a-1] && !armed && wheel[0]==0 && wheel[1]==0) {
        uint8_t j=f.a-1;
        if (!strcmp(f.op,"SINIT") && j<2 && angle[j]<0 && !f.ttl) {
          stop(now); angle[j]=goal[j]=f.b; reply.a=11;
        } else if (!strcmp(f.op,"SERVO") && f.ttl>0 && angle[j]>=0 &&
                   (j<2 || (feedbackKnown[j] && (uint32_t)(now-feedbackAt[j])<1500))) {
          for (uint8_t i=0;i<4;++i) if (i!=j) goal[i]=angle[i];
          goal[j]=f.b; lastMotion=now; lease=f.ttl; reply.a=7;
        } else { stop(now); reply.a=4; return reply; }
      } else { stop(now); reply.a=2; return reply; }
    }
    strcpy(reply.op,"ACK"); reply.b=armed; return reply;
  }
};
}
