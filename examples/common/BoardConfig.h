/**
 * @file BoardConfig.h
 * @brief Example board configuration for ESP32-S2 / ESP32-S3 reference hardware.
 *
 * Adjust these values for your board. The Arduino example passes the pins
 * to the Wire adapter. The driver receives transport callbacks through Config.
 */

#pragma once

#include <stdint.h>

#include "examples/common/I2cTransport.h"

namespace board {

/// @brief I2C SDA pin (data line). Example default for ESP32-S2/S3.
static constexpr int I2C_SDA = 8;

/// @brief I2C SCL pin (clock line). Example default for ESP32-S2/S3.
static constexpr int I2C_SCL = 9;

/// @brief I2C clock frequency in Hz.
static constexpr uint32_t I2C_FREQ_HZ = 400000;

/// @brief I2C timeout in milliseconds for example transactions.
///
/// Ten milliseconds leaves controller/scheduling margin above the roughly
/// 3 ms wire time for a 128-byte transaction at the configured 400 kHz clock.
static constexpr uint16_t I2C_TIMEOUT_MS = 10;

/// @brief Initialize I2C for examples using the default config.
inline bool initI2c(transport::WireContext& context, TwoWire& wire) {
  return transport::initWire(context, wire, I2C_SDA, I2C_SCL,
                             I2C_FREQ_HZ, I2C_TIMEOUT_MS);
}

}  // namespace board
