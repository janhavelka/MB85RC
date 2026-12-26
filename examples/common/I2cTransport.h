/**
 * @file I2cTransport.h
 * @brief Wire-based I2C transport adapter for MB85RC examples.
 *
 * This file provides Wire-compatible I2C callbacks that can be
 * used with the MB85RC driver. The library does not depend on Wire
 * directly; this adapter bridges them. The application must serialize the bus
 * for the complete callback: Arduino Wire's internal mutex acquisition is not
 * bounded by setTimeOut(), so the controller must remain uncontended.
 *
 * NOT part of the library API. Example-only.
 */

#pragma once

#include <Arduino.h>
#include <Wire.h>
#if defined(ARDUINO_ARCH_ESP32)
#include <esp_arduino_version.h>
#endif

#include "MB85RC/Config.h"

namespace transport {

/// Wire capacity owned by this adapter. The core's staging bound and the
/// framework buffer are independent, so use the smaller value.
#if defined(I2C_BUFFER_LENGTH)
static constexpr size_t WIRE_BUFFER_BYTES = I2C_BUFFER_LENGTH;
#elif defined(BUFFER_LENGTH)
static constexpr size_t WIRE_BUFFER_BYTES = BUFFER_LENGTH;
#else
static constexpr size_t WIRE_BUFFER_BYTES = 32U;
#endif
static constexpr size_t MAX_TX_BYTES =
    (WIRE_BUFFER_BYTES < MB85RC::MAX_TRANSPORT_TX_BYTES)
        ? WIRE_BUFFER_BYTES
        : MB85RC::MAX_TRANSPORT_TX_BYTES;
static constexpr size_t MAX_RX_BYTES =
    (WIRE_BUFFER_BYTES < MB85RC::MAX_TRANSPORT_RX_BYTES)
        ? WIRE_BUFFER_BYTES
        : MB85RC::MAX_TRANSPORT_RX_BYTES;

/// Managed state prevents callbacks from entering Wire after failed re-init,
/// when Arduino-ESP32 may have no buffers and cannot safely close a transaction.
struct WireContext {
  TwoWire* wire = nullptr;
  bool ready = false;
  bool resetSafe = true;  ///< False if the legacy core may still own its mutex.
};

/// Apply the driver's per-transaction limit without changing the owner's default.
class ScopedWireTimeout {
 public:
  ScopedWireTimeout(TwoWire& wire, uint16_t timeoutMs)
      : _wire(wire), _previousTimeoutMs(wire.getTimeOut()) {
    _wire.setTimeOut(timeoutMs);
  }
  ~ScopedWireTimeout() { _wire.setTimeOut(_previousTimeoutMs); }
  ScopedWireTimeout(const ScopedWireTimeout&) = delete;
  ScopedWireTimeout& operator=(const ScopedWireTimeout&) = delete;

 private:
  TwoWire& _wire;
  uint16_t _previousTimeoutMs;
};

#if defined(ARDUINO_ARCH_ESP32)
static constexpr bool WIRE_RELEASES_MISSING_BUFFERS =
    ESP_ARDUINO_VERSION >= ESP_ARDUINO_VERSION_VAL(3, 3, 11);
#else
static constexpr bool WIRE_RELEASES_MISSING_BUFFERS = true;
#endif

inline uint8_t closeTransmission(WireContext& context, uint8_t addr) {
  const uint8_t result = context.wire->endTransmission(true);
#if defined(ARDUINO_ARCH_ESP32) || defined(MB85RC_TEST_WIRE_STUB)
  if (result == 4U) {
    // The current ESP32 core releases its mutex from requestFrom's missing-buffer
    // path. The legacy 3.2.0 core does not; never enter end()/begin() with a
    // possibly held legacy mutex. That exceptional case needs a board restart.
    if (WIRE_RELEASES_MISSING_BUFFERS) {
      (void)context.wire->requestFrom(addr, static_cast<size_t>(0U));
    } else {
      context.resetSafe = false;
    }
    context.ready = false;
  }
#else
  (void)addr;
#endif
  return result;
}

inline bool interfaceReset(WireContext& context, int sda, int scl,
                           uint32_t freq, uint16_t timeoutMs) {
  context.ready = false;
  if (context.wire == nullptr || !context.resetSafe) {
    return false;
  }
  TwoWire& wire = *context.wire;
  wire.end();
#if defined(ARDUINO_ARCH_ESP32) || defined(MB85RC_TEST_WIRE_STUB)
  // 9 SCL pulses + STOP is the standard bus recovery / interface-reset sequence.
  // Open drain only: a stuck slave may be holding SDA low, and a push-pull
  // HIGH would short both output stages together.
  const uint32_t startedUs = micros();
  const uint32_t timeoutUs = static_cast<uint32_t>(timeoutMs) * 1000U;
  pinMode(scl, OUTPUT_OPEN_DRAIN);
  pinMode(sda, OUTPUT_OPEN_DRAIN);
  digitalWrite(sda, HIGH);
  const auto releaseClock = [&]() {
    digitalWrite(scl, HIGH);
    while (digitalRead(scl) == LOW) {
      if (static_cast<uint32_t>(micros() - startedUs) >= timeoutUs) {
        digitalWrite(sda, HIGH);
        return false;
      }
      delay(1);
    }
    if (static_cast<uint32_t>(micros() - startedUs) >= timeoutUs) {
      digitalWrite(sda, HIGH);
      return false;
    }
    return true;
  };
  if (!releaseClock()) return false;
  for (int i = 0; i < 9; i++) {
    digitalWrite(scl, LOW);
    delayMicroseconds(5);
    if (!releaseClock()) return false;
    delayMicroseconds(5);
  }

  // STOP: SDA rises while SCL is high.
  digitalWrite(scl, LOW);
  digitalWrite(sda, LOW);
  delayMicroseconds(5);
  if (!releaseClock()) return false;
  delayMicroseconds(5);
  digitalWrite(sda, HIGH);
  delayMicroseconds(5);
  if (digitalRead(sda) == LOW || digitalRead(scl) == LOW) return false;
  if (wire.setBufferSize(WIRE_BUFFER_BYTES) < WIRE_BUFFER_BYTES) {
    return false;
  }
  const bool started = wire.begin(sda, scl, freq);
  wire.setTimeOut(timeoutMs);
  context.ready = started;
  return context.ready;
#else
  // This example package targets ESP32-S2/S3. Keep transaction callbacks
  // portable, but do not pretend the ESP32 pin-recovery/init API exists on AVR.
  (void)sda;
  (void)scl;
  (void)freq;
  (void)timeoutMs;
  return false;
#endif
}

inline MB85RC::TransportResult mapWireResult(uint8_t result, size_t txBytes,
                                             size_t rxBytes,
                                             bool memoryWriteMayCommit = false) {
  const MB85RC::WriteCommit uncertainCommit =
      memoryWriteMayCommit ? MB85RC::WriteCommit::INDETERMINATE
                           : MB85RC::WriteCommit::NOT_APPLICABLE;
  switch (result) {
    case 0:
      return MB85RC::TransportResult::Ok(txBytes, rxBytes);
    case 1:
      return MB85RC::TransportResult::Error(
          MB85RC::TransportCode::IO_ERROR, result,
          memoryWriteMayCommit ? MB85RC::WriteCommit::NOT_COMMITTED
                               : MB85RC::WriteCommit::NOT_APPLICABLE);
    case 2:
      return MB85RC::TransportResult::Error(
          MB85RC::TransportCode::NACK_UNSPECIFIED, result, uncertainCommit);
    case 3:
      return MB85RC::TransportResult::Error(MB85RC::TransportCode::NACK_DATA,
                                             result, uncertainCommit);
    case 4:
      return MB85RC::TransportResult::Error(MB85RC::TransportCode::BUS_ERROR,
                                             result, uncertainCommit);
    case 5:
      return MB85RC::TransportResult::Error(MB85RC::TransportCode::TIMEOUT,
                                             result, uncertainCommit);
    default:
      return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR,
                                             result, uncertainCommit);
  }
}

/**
 * @brief Wire-based I2C write implementation.
 *
 * Pass to Config::i2cWrite and pass the initialized WireContext to i2cUser.
 * The callback applies its timeout for the physical transaction, then restores
 * the owner's previous Wire timeout on every return path.
 *
 * @param addr I2C 7-bit address
 * @param data Data buffer to send
 * @param len Number of bytes
 * @param timeoutMs Per-transaction timeout in MB85RC's supported 1..1000 ms range
 * @param user Pointer to the initialized WireContext
 * @return Terminal result for exactly one physical I2C transaction.
 */
inline MB85RC::TransportResult wireWrite(uint8_t addr, const uint8_t* data,
                                         size_t len, uint32_t timeoutMs,
                                         void* user) {
  WireContext* context = static_cast<WireContext*>(user);
  if (context == nullptr || !context->ready || context->wire == nullptr) {
    return MB85RC::TransportResult::Error(
        MB85RC::TransportCode::IO_ERROR, -1,
        MB85RC::WriteCommit::NOT_COMMITTED);
  }
  TwoWire* wire = context->wire;
  if (!data || len == 0) {
    return MB85RC::TransportResult::Error(
        MB85RC::TransportCode::IO_ERROR, -2,
        MB85RC::WriteCommit::NOT_COMMITTED);
  }

  if (len > MAX_TX_BYTES) {
    return MB85RC::TransportResult::Error(
        MB85RC::TransportCode::IO_ERROR, static_cast<int32_t>(len),
        MB85RC::WriteCommit::NOT_COMMITTED);
  }

  if (timeoutMs < MB85RC::MIN_I2C_TIMEOUT_MS ||
      timeoutMs > MB85RC::MAX_I2C_TIMEOUT_MS) {
    return MB85RC::TransportResult::Error(
        MB85RC::TransportCode::IO_ERROR, -6,
        MB85RC::WriteCommit::NOT_COMMITTED);
  }
  ScopedWireTimeout timeout(*wire, static_cast<uint16_t>(timeoutMs));
  wire->beginTransmission(addr);
  size_t written = wire->write(data, len);
  if (written != len) {
    // The managed buffer bound makes this unreachable during normal operation.
    // Close the transaction to release Wire's lock. ESP32 result 2 can represent
    // a NACK on any byte, so a nonzero buffered prefix remains indeterminate.
    const uint8_t cleanupResult = closeTransmission(*context, addr);
    const size_t completed = (cleanupResult == 0U) ? written : 0U;
    const bool noDataAccepted =
        written == 0U || cleanupResult == 1U;
    return MB85RC::TransportResult::Error(
        MB85RC::TransportCode::IO_ERROR, static_cast<int32_t>(written),
        noDataAccepted ? MB85RC::WriteCommit::NOT_COMMITTED
                       : MB85RC::WriteCommit::INDETERMINATE,
        completed, 0U);
  }

  uint8_t result = closeTransmission(*context, addr);
  return mapWireResult(result, len, 0U, true);
}

/**
 * @brief Wire-based I2C write-read implementation.
 *
 * Pass to Config::i2cWriteRead and pass the initialized WireContext to i2cUser.
 * The callback applies its timeout for the physical transaction, then restores
 * the owner's previous Wire timeout on every return path.
 *
 * @param addr I2C 7-bit address
 * @param tx TX buffer to send (nullable when txLen == 0)
 * @param txLen TX length
 * @param rx RX buffer for readback
 * @param rxLen RX length
 * @param timeoutMs Per-transaction timeout in MB85RC's supported 1..1000 ms range
 * @param user Pointer to the initialized WireContext
 * @return Terminal result for exactly one physical I2C transaction.
 */
inline MB85RC::TransportResult wireWriteRead(uint8_t addr, const uint8_t* tx,
                                             size_t txLen, uint8_t* rx,
                                             size_t rxLen, uint32_t timeoutMs,
                                             void* user) {
  WireContext* context = static_cast<WireContext*>(user);
  if (context == nullptr || !context->ready || context->wire == nullptr) {
    return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR, -1);
  }
  TwoWire* wire = context->wire;
  if ((txLen > 0 && tx == nullptr) || (rxLen > 0 && rx == nullptr)) {
    return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR, -2);
  }
  if (txLen == 0 && rxLen == 0) {
    return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR, -3);
  }
  if (txLen > MAX_TX_BYTES || rxLen > MAX_RX_BYTES) {
    return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR, -4);
  }

  if (timeoutMs < MB85RC::MIN_I2C_TIMEOUT_MS ||
      timeoutMs > MB85RC::MAX_I2C_TIMEOUT_MS) {
    return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR, -6);
  }
  ScopedWireTimeout timeout(*wire, static_cast<uint16_t>(timeoutMs));
  if (txLen > 0) {
    wire->beginTransmission(addr);
    size_t written = wire->write(tx, txLen);
    if (written != txLen) {
      // The managed bound makes this abnormal. Closing the transaction may
      // physically send the buffered prefix, which is reported truthfully.
      const uint8_t cleanupResult = closeTransmission(*context, addr);
      const size_t completed = (cleanupResult == 0U) ? written : 0U;
      return MB85RC::TransportResult::Error(
          MB85RC::TransportCode::IO_ERROR, static_cast<int32_t>(written),
          MB85RC::WriteCommit::NOT_APPLICABLE, completed, 0U);
    }

    const bool stopAfterWrite = rxLen == 0U;
    uint8_t result = stopAfterWrite ? closeTransmission(*context, addr)
                                   : wire->endTransmission(false);
    if (result != 0) {
      if (!stopAfterWrite) {
        (void)closeTransmission(*context, addr);
        context->ready = false;
      }
      return mapWireResult(result, 0U, 0U);
    }
    if (stopAfterWrite) {
      return MB85RC::TransportResult::Ok(txLen, 0U);
    }
  }

  size_t read = wire->requestFrom(addr, static_cast<uint8_t>(rxLen));
  if (read != rxLen) {
    // Wire discards the backend error: NACK, timeout, and other failures can
    // all yield a short read. A byte count alone cannot identify a NACK.
    return MB85RC::TransportResult::Error(
        MB85RC::TransportCode::IO_ERROR, static_cast<int32_t>(read),
        MB85RC::WriteCommit::NOT_APPLICABLE, 0U, read);
  }

  for (size_t i = 0; i < rxLen; ++i) {
    if (wire->available()) {
      rx[i] = static_cast<uint8_t>(wire->read());
    } else {
      return MB85RC::TransportResult::Error(
          MB85RC::TransportCode::IO_ERROR, static_cast<int32_t>(i),
          MB85RC::WriteCommit::NOT_APPLICABLE, 0U, i);
    }
  }

  return MB85RC::TransportResult::Ok(txLen, rxLen);
}

/**
 * @brief Wire implementation of the reserved Device ID transaction.
 *
 * Device ID is deliberately routed through the special callback. It reuses the
 * Wire transaction helper internally, but Config::i2cWriteRead is never asked
 * by the core to accept the reserved 0x7C address.
 * High-speed and Sleep controller sequences remain unsupported by this simple
 * example adapter.
 */
inline MB85RC::TransportResult wireSpecial(
    MB85RC::I2cSpecialOp op, const MB85RC::I2cSpecialTransfer& transfer,
    uint32_t timeoutMs, void* user) {
  if (op != MB85RC::I2cSpecialOp::READ_DEVICE_ID ||
      transfer.txData == nullptr || transfer.txLen != 1U ||
      transfer.rxData == nullptr || transfer.rxLen != MB85RC::cmd::DEVICE_ID_LEN) {
    return MB85RC::TransportResult::Error(MB85RC::TransportCode::IO_ERROR, -5);
  }
  return wireWriteRead(0x7CU, transfer.txData, transfer.txLen, transfer.rxData,
                       transfer.rxLen, timeoutMs, user);
}

/**
 * @brief Initialize Wire on the supplied SDA and SCL pins.
 *
 * @param context Adapter state retained for the lifetime of the driver binding
 * @param wire Wire instance owned by the application
 * @param sda SDA pin number
 * @param scl SCL pin number
 * @param freq I2C clock frequency in Hz (default 400kHz)
 * @param timeoutMs I2C timeout in milliseconds (default 50ms)
 * @return true on success
 */
inline bool initWire(WireContext& context, TwoWire& wire, int sda, int scl,
                     uint32_t freq = 400000, uint16_t timeoutMs = 50) {
  context.wire = &wire;
  return interfaceReset(context, sda, scl, freq, timeoutMs);
}

}  // namespace transport
