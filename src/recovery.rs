//! Deterministic, bounded exponential reconnect schedule.
//! The retry timer is driven by a monotonic clock in the caller.
#[derive(Clone, Debug)]
pub struct RetrySchedule {
    initial_ms: u64,
    max_ms: u64,
    next_at_ms: u64,
    following_delay_ms: u64,
    failures: u32,
}
impl Default for RetrySchedule {
    fn default() -> Self { Self::new(250, 8_000) }
}
impl RetrySchedule {
    pub fn new(initial_ms:u64, max_ms:u64) -> Self {
        let initial_ms = initial_ms.max(1);
        Self {
            initial_ms,
            max_ms: max_ms.max(initial_ms),
            next_at_ms: 0,
            following_delay_ms: initial_ms,
            failures: 0,
        }
    }
    pub fn ready(&self, now_ms:u64) -> bool { now_ms >= self.next_at_ms }
    pub fn failures(&self) -> u32 { self.failures }
    pub fn next_at_ms(&self) -> u64 { self.next_at_ms }
    pub fn failed(&mut self, now_ms:u64) {
        let delay=self.following_delay_ms;
        self.next_at_ms=now_ms.saturating_add(delay);
        self.following_delay_ms=delay.saturating_mul(2).min(self.max_ms);
        self.failures=self.failures.saturating_add(1);
    }
    pub fn recovered(&mut self) {
        self.next_at_ms=0;
        self.following_delay_ms=self.initial_ms;
        self.failures=0;
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exponential_capped() {
        let mut s=RetrySchedule::new(250,1000);
        assert!(s.ready(0));
        s.failed(0); assert_eq!(s.next_at_ms(),250); assert!(!s.ready(249));
        s.failed(250); assert_eq!(s.next_at_ms(),750);
        s.failed(750); assert_eq!(s.next_at_ms(),1750);
        s.failed(1750); assert_eq!(s.next_at_ms(),2750);
        assert!(s.ready(2750)); assert_eq!(s.failures(),4);
    }
    #[test]
    fn recovery_resets_backoff() {
        let mut s=RetrySchedule::default();
        s.failed(100); s.failed(400);
        s.recovered(); assert!(s.ready(0)); assert_eq!(s.failures(),0);
        s.failed(200); assert_eq!(s.next_at_ms(),450);
    }
    #[test]
    fn monotonic_overflow_saturates() {
        let mut s=RetrySchedule::default();
        s.failed(u64::MAX-10);
        assert_eq!(s.next_at_ms(),u64::MAX);
    }
    #[test]
    fn invalid_bounds_corrected() {
        let mut s=RetrySchedule::new(0,0);
        s.failed(2); assert_eq!(s.next_at_ms(),3);
        s.failed(3); assert_eq!(s.next_at_ms(),4);
    }
}
