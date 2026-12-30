#pragma once
#include <math.h>
#include "flight_config.h"
#include "command_protocol.h"

struct GestureMotion { float roll; float pitch; };

static inline float gestureAxis(int value, int low, int high, int outerHigh) {
  if (low <= 0 || high >= outerHigh || low > high) return 0;
  if (value < low) return (float)(value - low) / low;
  if (value > high) return (float)(value - high) / (outerHigh - high);
  return 0;
}

static inline GestureMotion gesturePosition(const CommandPacket &p) {
  GestureMotion zero = {0, 0};
  bool openAction = !strcmp(p.action, "HOLD") || !strcmp(p.action, "FORWARD") ||
                    !strcmp(p.action, "BACK") || !strcmp(p.action, "LEFT") || !strcmp(p.action, "RIGHT");
  if (!openAction || p.raw != 2 || p.stable != 2 || p.x < 0 || p.x >= 96 || p.y < 0 || p.y >= 72)
    return zero;
  float x = gestureAxis(p.x, FLIGHT_POSITION_X_MIN, FLIGHT_POSITION_X_MAX, 95) * FLIGHT_POSITION_X_GAIN;
  float y = -gestureAxis(p.y, FLIGHT_POSITION_Y_MIN, FLIGHT_POSITION_Y_MAX, 71) * FLIGHT_POSITION_Y_GAIN;
  float maxRoll = FLIGHT_MOVE_ROLL, maxPitch = FLIGHT_MOVE_PITCH;
  if (!isfinite(x) || !isfinite(y) || !isfinite(maxRoll) || !isfinite(maxPitch) ||
      maxRoll < 0 || maxRoll > 1 || maxPitch < 0 || maxPitch > 1) return zero;
  float length = sqrtf(x*x + y*y);
  if (length > 1) { x /= length; y /= length; }
  // An elliptical bound also works when roll and pitch limits differ.
  GestureMotion result = {x * maxRoll, y * maxPitch};
  return result;
}

static inline GestureMotion slewGestureMotion(GestureMotion current, GestureMotion target, float step) {
  if (!isfinite(step) || step <= 0) return current;
  float dx = target.roll - current.roll, dy = target.pitch - current.pitch;
  float distance = sqrtf(dx*dx + dy*dy);
  if (distance <= step) return target;
  GestureMotion result = {current.roll + dx * step / distance, current.pitch + dy * step / distance};
  return result;
}
