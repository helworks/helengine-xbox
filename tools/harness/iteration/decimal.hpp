#pragma once

#include <charconv>
#include <cstddef>
#include <cstdint>
#include <cstring>

// Fixed-capacity decimal conversion from the tested algorithm in
// docs/codex/platform-resume/ps2-build/from-chars-fallback.patch.
namespace xbox_decimal {
    /// <summary>Fixed-capacity unsigned integer (little-endian 32-bit words) for exact decimal-to-binary rounding.</summary>
    /// <remarks>4096 bits cover the largest operand: 10^1123 shifted left by 64 bits.</remarks>
    struct DecimalBigInteger {
        static constexpr size_t Capacity = 128;
        uint32_t Words[Capacity];
        size_t Count = 0;

        /// <summary>Replaces the value with value * factor + addend.</summary>
        void MultiplyAdd(uint32_t factor, uint32_t addend) {
            uint64_t carry = addend;
            for (size_t index = 0; index < Count; ++index) {
                const uint64_t product = static_cast<uint64_t>(Words[index]) * factor + carry;
                Words[index] = static_cast<uint32_t>(product);
                carry = product >> 32;
            }
            if (carry != 0) {
                Words[Count++] = static_cast<uint32_t>(carry);
            }
        }

        /// <summary>Multiplies the value by 10^power.</summary>
        void MultiplyByPowerOfTen(int64_t power) {
            for (; power >= 9; power -= 9) {
                MultiplyAdd(1000000000u, 0);
            }
            static constexpr uint32_t SmallPowers[9] = {1u, 10u, 100u, 1000u, 10000u, 100000u, 1000000u, 10000000u, 100000000u};
            MultiplyAdd(SmallPowers[power], 0);
        }

        /// <summary>Number of significant bits; zero for zero.</summary>
        size_t BitLength() const {
            if (Count == 0) {
                return 0;
            }
            size_t bits = (Count - 1) * 32;
            for (uint32_t top = Words[Count - 1]; top != 0; top >>= 1) {
                ++bits;
            }
            return bits;
        }

        /// <summary>Shifts left by the given number of bits.</summary>
        void ShiftLeft(size_t bits) {
            if (Count == 0) {
                return;
            }
            const size_t wordShift = bits / 32;
            const unsigned bitShift = static_cast<unsigned>(bits % 32);
            const size_t oldCount = Count;
            const size_t newCount = oldCount + wordShift + 1;
            for (size_t index = newCount; index-- > 0;) {
                uint32_t word = 0;
                if (index >= wordShift) {
                    const size_t source = index - wordShift;
                    if (source < oldCount) {
                        word = Words[source] << bitShift;
                    }
                    if (bitShift != 0 && source >= 1 && source - 1 < oldCount) {
                        word |= Words[source - 1] >> (32 - bitShift);
                    }
                }
                Words[index] = word;
            }
            Count = newCount;
            Trim();
        }

        /// <summary>Shifts right by the given number of bits.</summary>
        /// <returns>True when a nonzero bit was shifted out.</returns>
        bool ShiftRight(size_t bits) {
            const size_t wordShift = bits / 32;
            const unsigned bitShift = static_cast<unsigned>(bits % 32);
            bool lost = false;
            for (size_t index = 0; index < wordShift && index < Count; ++index) {
                lost = lost || Words[index] != 0;
            }
            if (wordShift >= Count) {
                Count = 0;
                return lost;
            }
            if (bitShift != 0) {
                lost = lost || (Words[wordShift] & ((1u << bitShift) - 1u)) != 0;
            }
            const size_t newCount = Count - wordShift;
            for (size_t index = 0; index < newCount; ++index) {
                uint32_t word = Words[index + wordShift] >> bitShift;
                if (bitShift != 0 && index + wordShift + 1 < Count) {
                    word |= Words[index + wordShift + 1] << (32 - bitShift);
                }
                Words[index] = word;
            }
            Count = newCount;
            Trim();
            return lost;
        }

        /// <summary>Three-way comparison.</summary>
        int Compare(const DecimalBigInteger& other) const {
            if (Count != other.Count) {
                return Count < other.Count ? -1 : 1;
            }
            for (size_t index = Count; index-- > 0;) {
                if (Words[index] != other.Words[index]) {
                    return Words[index] < other.Words[index] ? -1 : 1;
                }
            }
            return 0;
        }

        /// <summary>Subtracts a value that is not greater than this one.</summary>
        void Subtract(const DecimalBigInteger& other) {
            uint64_t borrow = 0;
            for (size_t index = 0; index < Count; ++index) {
                const uint64_t subtrahend = (index < other.Count ? other.Words[index] : 0u) + borrow;
                borrow = Words[index] < subtrahend ? 1 : 0;
                Words[index] = static_cast<uint32_t>((static_cast<uint64_t>(Words[index]) + (borrow << 32)) - subtrahend);
            }
            Trim();
        }

        /// <summary>Low 64 bits.</summary>
        uint64_t Low64() const {
            return (Count > 0 ? Words[0] : 0u) | (Count > 1 ? static_cast<uint64_t>(Words[1]) << 32 : 0u);
        }

        /// <summary>Drops leading zero words.</summary>
        void Trim() {
            while (Count != 0 && Words[Count - 1] == 0) {
                --Count;
            }
        }
    };

    /// <summary>Rounds q * 2^lsbExponent (+ a nonzero remainder when sticky) to IEEE64 with round-half-even, including subnormals.</summary>
    /// <param name="q">Nonzero significand bits.</param>
    /// <param name="lsbExponent">Binary exponent of the lowest bit of q.</param>
    /// <param name="sticky">True when the exact value is strictly above q * 2^lsbExponent.</param>
    /// <param name="negative">Sign of the result.</param>
    /// <param name="bits">Receives the IEEE64 bit pattern.</param>
    /// <returns>False when the magnitude rounds to zero or to infinity.</returns>
    inline bool RoundBinaryToDoubleBits(uint64_t q, int64_t lsbExponent, bool sticky, bool negative, uint64_t& bits) {
        int64_t length = 0;
        for (uint64_t rest = q; rest != 0; rest >>= 1) {
            ++length;
        }
        const int64_t leading = length - 1 + lsbExponent;
        const bool normal = leading >= -1022;
        const int64_t shift = normal ? length - 53 : -1074 - lsbExponent;
        uint64_t mantissa = 0;
        if (shift <= 0) {
            mantissa = q << -shift;
        } else if (shift <= 64) {
            const bool guard = ((q >> (shift - 1)) & 1u) != 0;
            const bool below = sticky || (shift > 1 && (q & ((static_cast<uint64_t>(1) << (shift - 1)) - 1u)) != 0);
            mantissa = shift == 64 ? 0 : q >> shift;
            if (guard && (below || (mantissa & 1u) != 0)) {
                ++mantissa;
            }
        }
        // Normal: the hidden bit (2^52) carries into the exponent field, so a rounding carry to 2^53 lands on the next binade.
        bits = normal ? (static_cast<uint64_t>(leading + 1022) << 52) + mantissa : mantissa;
        if (bits == 0 || bits >= 0x7ff0000000000000ull) {
            return false;
        }
        if (negative) {
            bits |= 0x8000000000000000ull;
        }
        return true;
    }

    /// <summary>
    /// Matches std::from_chars(first, last, value, chars_format::general) for decimal text: optional '-', digits with an
    /// optional '.', at least one digit, optional exponent consumed only when it has digits. Rounding is exact integer
    /// arithmetic (round-half-even, subnormals included); no floating-point operation, locale, allocation or C library
    /// parser is involved. Digits beyond the 800th significant digit only contribute a sticky bit, which preserves
    /// round-to-nearest-even for IEEE64 (no rounding boundary has more than 767 significant digits).
    /// </summary>
    /// <param name="first">First byte of the optionally negative decimal token.</param>
    /// <param name="last">One byte past the text.</param>
    /// <param name="value">Receives the parsed value; left unchanged on error.</param>
    /// <returns>invalid_argument with ptr == first, result_out_of_range when a nonzero value rounds to zero or infinity, otherwise success.</returns>
    inline std::from_chars_result ParseDecimalDoubleWithoutFromChars(const char* first, const char* last, double& value) {
        constexpr size_t MaxSignificantDigits = 800;
        constexpr int64_t ExponentLimit = static_cast<int64_t>(1) << 50;
        char digits[MaxSignificantDigits];
        size_t kept = 0;
        int64_t scale = 0;
        bool sawDigit = false;
        bool droppedNonzero = false;
        const char* cursor = first;
        const bool negative = cursor != last && *cursor == '-';
        if (negative) {
            ++cursor;
        }
        while (cursor != last && *cursor >= '0' && *cursor <= '9') {
            const char digit = *cursor++;
            sawDigit = true;
            if (kept == 0 && digit == '0') {
                continue;
            }
            if (kept < MaxSignificantDigits) {
                digits[kept++] = digit;
            } else {
                ++scale;
                droppedNonzero = droppedNonzero || digit != '0';
            }
        }
        if (cursor != last && *cursor == '.') {
            ++cursor;
            while (cursor != last && *cursor >= '0' && *cursor <= '9') {
                const char digit = *cursor++;
                sawDigit = true;
                if (kept == 0 && digit == '0') {
                    --scale;
                    continue;
                }
                if (kept < MaxSignificantDigits) {
                    digits[kept++] = digit;
                    --scale;
                } else {
                    droppedNonzero = droppedNonzero || digit != '0';
                }
            }
        }
        if (!sawDigit) {
            return std::from_chars_result{first, std::errc::invalid_argument};
        }
        if (cursor != last && (*cursor == 'e' || *cursor == 'E')) {
            const char* exponentCursor = cursor + 1;
            bool negativeExponent = false;
            if (exponentCursor != last && (*exponentCursor == '+' || *exponentCursor == '-')) {
                negativeExponent = *exponentCursor == '-';
                ++exponentCursor;
            }
            if (exponentCursor != last && *exponentCursor >= '0' && *exponentCursor <= '9') {
                int64_t exponent = 0;
                while (exponentCursor != last && *exponentCursor >= '0' && *exponentCursor <= '9') {
                    if (exponent < ExponentLimit) {
                        exponent = exponent * 10 + (*exponentCursor - '0');
                    }
                    ++exponentCursor;
                }
                scale += negativeExponent ? -exponent : exponent;
                cursor = exponentCursor;
            }
        }
        if (kept == 0) {
            value = negative ? -0.0 : 0.0;
            return std::from_chars_result{cursor, std::errc()};
        }
        // The value lies in [10^(magnitude - 1), 10^magnitude). From 10^309 up it rounds to infinity; below 10^-324
        // (under half the smallest subnormal) it rounds to zero.
        const int64_t magnitude = static_cast<int64_t>(kept) + scale;
        if (magnitude >= 310 || magnitude <= -324) {
            return std::from_chars_result{cursor, std::errc::result_out_of_range};
        }
        DecimalBigInteger numerator;
        for (size_t index = 0; index < kept; ++index) {
            numerator.MultiplyAdd(10u, static_cast<uint32_t>(digits[index] - '0'));
        }
        uint64_t significand = 0;
        int64_t lsbExponent = 0;
        bool sticky = droppedNonzero;
        if (scale >= 0) {
            numerator.MultiplyByPowerOfTen(scale);
            const size_t length = numerator.BitLength();
            if (length > 64) {
                lsbExponent = static_cast<int64_t>(length - 64);
                sticky = numerator.ShiftRight(length - 64) || sticky;
            }
            significand = numerator.Low64();
        } else {
            DecimalBigInteger denominator;
            denominator.Words[0] = 1u;
            denominator.Count = 1;
            denominator.MultiplyByPowerOfTen(-scale);
            // Scale so that floor(numerator / denominator) lies in [2^62, 2^64), then divide bit by bit.
            const int64_t shift = static_cast<int64_t>(denominator.BitLength()) - static_cast<int64_t>(numerator.BitLength()) + 63;
            if (shift >= 0) {
                numerator.ShiftLeft(static_cast<size_t>(shift));
            } else {
                denominator.ShiftLeft(static_cast<size_t>(-shift));
            }
            denominator.ShiftLeft(63);
            for (int bit = 63; bit >= 0; --bit) {
                if (numerator.Compare(denominator) >= 0) {
                    numerator.Subtract(denominator);
                    significand |= static_cast<uint64_t>(1) << bit;
                }
                if (bit != 0) {
                    denominator.ShiftRight(1);
                }
            }
            sticky = sticky || numerator.Count != 0;
            lsbExponent = -shift;
        }
        uint64_t bits = 0;
        if (!RoundBinaryToDoubleBits(significand, lsbExponent, sticky, negative, bits)) {
            return std::from_chars_result{cursor, std::errc::result_out_of_range};
        }
        std::memcpy(&value, &bits, sizeof(value));
        return std::from_chars_result{cursor, std::errc()};
    }

}

#ifdef NXDK
// The pinned nxdk libc++ supplies integer conversions only. The generated
// Number implementation also requires this general-format double overload.
_LIBCPP_BEGIN_NAMESPACE_STD
inline from_chars_result from_chars(const char* first, const char* last, double& value, chars_format format) noexcept {
    if (format != chars_format::general) {
        return {first, errc::invalid_argument};
    }
    return xbox_decimal::ParseDecimalDoubleWithoutFromChars(first, last, value);
}
_LIBCPP_END_NAMESPACE_STD
#endif
