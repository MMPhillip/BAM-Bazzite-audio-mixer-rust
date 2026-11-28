//! Persistent, single-threaded PipeWire session with bounded reconnection.
//! Native calls are confined to the daemon's control thread (not RT audio).
use crate::{device::Change, ipc::{NodeController, ObservedProps}, recovery::RetrySchedule};
use std::{ffi::c_void, marker::PhantomData, ptr::NonNull, rc::Rc, time::Instant};

#[link(name = "bam_pw_control", kind = "static")]
#[link(name = "pipewire-0.3")]
extern "C" {
    fn bam_pw_session_open(timeout_ms: u32) -> *mut c_void;
    fn bam_pw_session_close(session: *mut c_void);
    fn bam_pw_session_poll(session: *mut c_void) -> i32;
    fn bam_pw_session_ping(session: *mut c_void, timeout_ms: u32) -> i32;
    fn bam_pw_session_snapshot(
        session: *mut c_void, ids: *mut u32, capacity: usize, count: *mut usize
    ) -> i32;
    fn bam_pw_session_set(
        session: *mut c_void, node: u32, is_mute: i32, value: f32, timeout_ms: u32
    ) -> i32;
    fn bam_pw_session_read(
        session: *mut c_void, node: u32, flags: *mut u32,
        volume: *mut f32, mute: *mut i32, timeout_ms: u32
    ) -> i32;
}
pub struct NativeSession {
    ptr: NonNull<c_void>,
    // The event loop must only be accessed by its owner thread.
    _single_thread: PhantomData<Rc<()>>,
}
impl NativeSession {
    pub fn connect() -> Result<Self, i32> {
        let ptr = unsafe { bam_pw_session_open(600) };
        let ptr = NonNull::new(ptr).ok_or(21)?;
        Ok(Self { ptr, _single_thread: PhantomData })
    }
    pub fn poll(&mut self) -> Result<(), i32> {
        let code = unsafe { bam_pw_session_poll(self.ptr.as_ptr()) };
        if code == 0 { Ok(()) } else { Err(code) }
    }
    pub fn heartbeat(&mut self) -> Result<(), i32> {
        let code = unsafe { bam_pw_session_ping(self.ptr.as_ptr(), 250) };
        if code == 0 { Ok(()) } else { Err(code) }
    }
}
impl NodeController for NativeSession {
    fn list_nodes(&mut self) -> Result<Vec<u32>, i32> {
        let mut ids = [0u32; 512];
        let mut count = 0usize;
        let code = unsafe {
            bam_pw_session_snapshot(self.ptr.as_ptr(), ids.as_mut_ptr(),
                                    ids.len(), &mut count)
        };
        if code != 0 { return Err(code); }
        let mut result = ids[..count.min(ids.len())].to_vec();
        result.sort_unstable();
        Ok(result)
    }
    fn set_node(&mut self, id: u32, change: Change) -> Result<(), i32> {
        let (is_mute, value) = match change {
            Change::Volume(v) => (0, v),
            Change::Mute(muted) => (1, if muted {1.0} else {0.0}),
        };
        let code = unsafe { bam_pw_session_set(self.ptr.as_ptr(), id, is_mute, value, 600) };
        if code == 0 { Ok(()) } else { Err(code) }
    }
    fn read_node(&mut self, id: u32) -> Result<ObservedProps, i32> {
        let mut flags = 0u32;
        let mut volume = 0f32;
        let mut mute = 0i32;
        let status = unsafe {
            bam_pw_session_read(self.ptr.as_ptr(), id, &mut flags,
                                &mut volume, &mut mute, 400)
        };
        if status != 0 { return Err(status); }
        Ok(ObservedProps {
            volume: if flags & 1 != 0 {Some(volume)} else {None},
            mute: if flags & 2 != 0 {Some(mute != 0)} else {None},
        })
    }
}
impl Drop for NativeSession {
    fn drop(&mut self) {
        unsafe { bam_pw_session_close(self.ptr.as_ptr()); }
    }
}

/// Maintains one connection across requests. Failures are not masked: writes are
/// never replayed automatically, because the server may have applied them.
pub struct ResilientNative {
    session: Option<NativeSession>,
    retry: RetrySchedule,
    since: Instant,
    heartbeat_at_ms: u64,
}
impl Default for ResilientNative {
    fn default() -> Self { Self::new() }
}
impl ResilientNative {
    pub fn new() -> Self {
        Self {
            session: None,
            retry: RetrySchedule::default(),
            since: Instant::now(),
            heartbeat_at_ms: 0,
        }
    }
    fn now_ms(&self) -> u64 {
        self.since.elapsed().as_millis().min(u64::MAX as u128) as u64
    }
    fn dropped(&mut self) {
        self.session = None;
        let now = self.now_ms();
        self.retry.failed(now);
    }
    fn fatal(code: i32) -> bool {
        matches!(code, 1 | 5 | 8 | 9 | 10 | 21)
    }
    pub fn maintain(&mut self) {
        let now = self.now_ms();
        if let Some(session) = self.session.as_mut() {
            let status = session.poll().and_then(|_| {
                if now >= self.heartbeat_at_ms { session.heartbeat() } else { Ok(()) }
            });
            if let Err(_code) = status {
                self.dropped();
                return;
            }
            if now >= self.heartbeat_at_ms {
                self.heartbeat_at_ms = now.saturating_add(5_000);
            }
            return;
        }
        if !self.retry.ready(now) { return; }
        match NativeSession::connect() {
            Ok(session) => {
                self.session = Some(session);
                self.retry.recovered();
                self.heartbeat_at_ms = self.now_ms().saturating_add(5_000);
            }
            Err(_code) => self.retry.failed(self.now_ms()),
        }
    }
    fn check_error(&mut self, error: i32) {
        if Self::fatal(error) { self.dropped(); }
    }
}
impl NodeController for ResilientNative {
    fn list_nodes(&mut self) -> Result<Vec<u32>, i32> {
        self.maintain();
        let Some(session) = self.session.as_mut() else { return Err(21); };
        let result = session.list_nodes();
        if let Err(code) = result { self.check_error(code); }
        result
    }
    fn set_node(&mut self, id: u32, change: Change) -> Result<(), i32> {
        self.maintain();
        let Some(session) = self.session.as_mut() else { return Err(21); };
        let result = session.set_node(id, change);
        if let Err(code) = result { self.check_error(code); }
        result
    }
    fn read_node(&mut self, id: u32) -> Result<ObservedProps, i32> {
        self.maintain();
        let Some(session) = self.session.as_mut() else { return Err(21); };
        let result = session.read_node(id);
        if let Err(code) = result { self.check_error(code); }
        result
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn only_session_errors_force_reconnect() {
        assert!(ResilientNative::fatal(5));
        assert!(ResilientNative::fatal(9));
        assert!(!ResilientNative::fatal(4)); // stale node, not dead server
        assert!(!ResilientNative::fatal(7)); // node refused a param
    }
}
