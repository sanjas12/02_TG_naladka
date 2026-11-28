/// Restores the time axis of a numeric 16-bit archive counter.
pub fn unwrap_timestamp_counter(samples: &mut [f64]) {
    if samples.iter().any(|value| value.is_nan()) {
        return;
    }
    let mut previous = None;
    let mut offset = 0.0;
    for sample in samples {
        let raw = *sample;
        if let Some(previous_raw) = previous {
            if previous_raw - raw > 32_768.0 {
                offset += 65_536.0;
            }
        }
        *sample = raw + offset;
        previous = Some(raw);
    }
}

#[cfg(test)]
mod tests {
    use super::unwrap_timestamp_counter;

    #[test]
    fn unwraps_multiple_rollovers_and_keeps_small_backsteps() {
        let mut values = [65_535.0, 0.0, 10.0, 9.0, 65_534.0, 1.0];
        unwrap_timestamp_counter(&mut values);
        assert_eq!(
            values,
            [65_535.0, 65_536.0, 65_546.0, 65_545.0, 131_070.0, 131_073.0]
        );
    }

    #[test]
    fn keeps_entire_sequence_when_a_value_is_missing() {
        let mut values = [65_535.0, 0.0, f64::NAN];
        unwrap_timestamp_counter(&mut values);
        assert_eq!(values[..2], [65_535.0, 0.0]);
        assert!(values[2].is_nan());
    }
}
pub mod archive;
pub mod plc;
