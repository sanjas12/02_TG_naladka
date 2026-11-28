use std::collections::BTreeMap;

#[derive(Debug, PartialEq, Eq)]
pub struct Event {
    pub timestamp_us: i64,
    pub message: String,
    pub value: String,
}

#[derive(Debug, PartialEq, Eq)]
pub struct EventPair<'a> {
    pub channel_1: &'a Event,
    pub channel_2: &'a Event,
}

impl EventPair<'_> {
    pub fn delta_ms(&self) -> f64 {
        (i128::from(self.channel_2.timestamp_us) - i128::from(self.channel_1.timestamp_us)) as f64
            / 1000.0
    }
}

#[derive(Debug, Default)]
pub struct Comparison<'a> {
    pub pairs: Vec<EventPair<'a>>,
    pub only_channel_1: Vec<&'a Event>,
    pub only_channel_2: Vec<&'a Event>,
}

/// Pairs equal messages and values in chronological order for each key.
pub fn compare_events<'a>(
    channel_1: &'a [Event],
    channel_2: &'a [Event],
    tolerance_ms: u64,
) -> Comparison<'a> {
    let mut groups = BTreeMap::<_, [Vec<&Event>; 2]>::new();
    for (channel, events) in [channel_1, channel_2].into_iter().enumerate() {
        for event in events {
            groups
                .entry((event.message.as_str(), event.value.as_str()))
                .or_default()[channel]
                .push(event);
        }
    }

    let tolerance_us = i128::from(tolerance_ms) * 1000;
    let mut result = Comparison::default();
    for [mut left, mut right] in groups.into_values() {
        left.sort_by_key(|event| event.timestamp_us);
        right.sort_by_key(|event| event.timestamp_us);
        let mut left = left.into_iter().peekable();
        let mut right = right.into_iter().peekable();
        while let (Some(&channel_1), Some(&channel_2)) = (left.peek(), right.peek()) {
            let delta = i128::from(channel_2.timestamp_us) - i128::from(channel_1.timestamp_us);
            if delta < -tolerance_us {
                result.only_channel_2.push(channel_2);
                right.next();
            } else if delta > tolerance_us {
                result.only_channel_1.push(channel_1);
                left.next();
            } else {
                result.pairs.push(EventPair {
                    channel_1,
                    channel_2,
                });
                left.next();
                right.next();
            }
        }
        result.only_channel_1.extend(left);
        result.only_channel_2.extend(right);
    }
    result.pairs.sort_by_key(|pair| pair.channel_1.timestamp_us);
    result
        .only_channel_1
        .sort_by_key(|event| event.timestamp_us);
    result
        .only_channel_2
        .sort_by_key(|event| event.timestamp_us);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn event(timestamp_us: i64, value: &str) -> Event {
        Event {
            timestamp_us,
            message: "Событие PLC".into(),
            value: value.into(),
        }
    }

    #[test]
    fn pairs_duplicates_in_order_with_inclusive_tolerance() {
        let left = [event(200_000, "1"), event(0, "1"), event(50_000, "2")];
        let right = [
            event(100_000, "1"),
            event(250_000, "1"),
            event(-100_001, "1"),
            event(50_000, "3"),
        ];
        let result = compare_events(&left, &right, 100);
        assert_eq!(result.pairs.len(), 2);
        assert_eq!(result.pairs[0].delta_ms(), 100.0);
        assert_eq!(result.pairs[1].delta_ms(), 50.0);
        assert_eq!(result.only_channel_1, vec![&left[2]]);
        assert_eq!(result.only_channel_2, vec![&right[2], &right[3]]);
    }
}
