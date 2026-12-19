//! Word budgets: how far a text exceeds its limit, in steps that debt compares.

pub const STEP: usize = 50;

/// The whitespace-separated words of `text`.
pub fn count(text: &str) -> u64 {
    u64::try_from(text.split_whitespace().count()).unwrap_or(u64::MAX)
}

/// The steps by which `words` exceeds `maximum`, one per started `step` words.
///
/// Debt and changed checks accept each step on its own, so a text that is
/// already over its budget is reported again once it grows into the next step.
pub fn overrun(words: u64, maximum: u64, step: usize) -> Vec<u64> {
    (0..words.saturating_sub(maximum)).step_by(step).collect()
}

#[cfg(test)]
mod tests {
    use super::overrun;

    #[test]
    fn every_started_step_over_the_budget_counts() {
        assert!(overrun(10, 10, 5).is_empty());
        assert_eq!(overrun(11, 10, 5), [0]);
        assert_eq!(overrun(15, 10, 5), [0]);
        assert_eq!(overrun(16, 10, 5), [0, 5]);
    }
}
