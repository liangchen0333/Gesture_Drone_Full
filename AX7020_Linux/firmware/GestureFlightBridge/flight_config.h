#pragma once
#include <math.h>
#define FLIGHT_OUTPUT_ENABLED true // Props-off motor integration test.

/* Fill these five values after a tethered, props-off calibration. */
#define FLIGHT_TAKEOFF_THROTTLE 0.270000f
#define FLIGHT_HOVER_THROTTLE   0.240000f
#define FLIGHT_LAND_THROTTLE    0.170000f
#define FLIGHT_THROTTLE_RATE    0.150000f // normalized throttle per second
#define FLIGHT_TAKEOFF_MS       0U
#define FLIGHT_LAND_MS          3000U

#define FLIGHT_MOVE_ROLL        0.110000f
#define FLIGHT_MOVE_PITCH       0.110000f
// CMD1 position is 96x72; preserve the AX7020 center rectangle.
#define FLIGHT_POSITION_X_MIN   34
#define FLIGHT_POSITION_X_MAX   61
#define FLIGHT_POSITION_Y_MIN   25
#define FLIGHT_POSITION_Y_MAX   46
#define FLIGHT_POSITION_X_GAIN  1.000000f
#define FLIGHT_POSITION_Y_GAIN  1.500000f
#define FLIGHT_DIRECTION_RATE   0.060000f
#define FLIGHT_FRAME_TIMEOUT_MS 350U
#define FLIGHT_HEARTBEAT_MS     1500U

#define DRONE_WIFI_SSID         "YOUR_DRONE_SSID"
#define DRONE_WIFI_PASSWORD     "CHANGE_ME"
#define DRONE_IP_A              192
#define DRONE_IP_B              168
#define DRONE_IP_C              4
#define DRONE_IP_D              1
#define DRONE_UDP_PORT          14550

#define AX7020_UART_RX_PIN       20
#define AX7020_UART_TX_PIN       21

