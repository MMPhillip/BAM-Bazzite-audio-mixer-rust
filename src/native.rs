//! Persistent, single-owner PipeWire control connection.
//! Operates only on application stream nodes; submitted does not mean applied.
use crate::device::Change;
use crate::ipc::NodeController;
use std::{ffi::c_void, marker::PhantomData, ptr::NonNull, rc::Rc};

#[link(name = "bam_pw_control", kind = "static")]
#[link(name = "pipewire-0.3")]
extern "C" {
    fn bam_pw_session_open(timeout_ms: u32) -> *mut c_void;
    fn bam_pw_session_close(session: *mut c_void);
    fn bam_pw_session_list(session: *mut c_void, ids: *mut u32, capacity: usize) -> usize;
    fn bam_pw_session_set(
        session: *mut c_void,
        node: u32,
        is_mute: i32,
        value: f32,
        timeout_ms: u32,
    ) -> i32;
}
pub struct NativeSession {
    ptr: NonNull<c_void>,
    // A PipeWire loop is owned by a single thread. Do not Send/Sync this handle.
    _single_thread: PhantomData<Rc<()>>,
}
impl NativeSession {
    pub fn connect() -> Result<Self, String> {
        let ptr = unsafe { bam_pw_session_open(1500) };
        let ptr = NonNull::new(ptr).ok_or("PipeWire unavailable or connection timed out")?;
        Ok(Self { ptr, _single_thread: PhantomData })
    }
}
impl NodeController for NativeSession {
    fn list_nodes(&mut self) -> Vec<u32> {
        let count = unsafe { bam_pw_session_list(self.ptr.as_ptr(), std::ptr::null_mut(), 0) };
        let mut ids = vec![0u32; count.min(512)];
        let count = unsafe { bam_pw_session_list(self.ptr.as_ptr(), ids.as_mut_ptr(), ids.len()) };
        ids.truncate(count.min(ids.len()));
        ids.sort_unstable();
        ids
    }
    fn set_node(&mut self, id: u32, change: Change) -> Result<(), i32> {
        let (is_mute, value) = match change {
            Change::Volume(v) => (0, v),
            Change::Mute(muted) => (1, if muted {1.0} else {0.0}),
        };
        let code = unsafe { bam_pw_session_set(self.ptr.as_ptr(), id, is_mute, value, 750) };
        if code == 0 { Ok(()) } else { Err(code) }
    }
}
impl Drop for NativeSession {
    fn drop(&mut self) {
        unsafe { bam_pw_session_close(self.ptr.as_ptr()); }
    }
}
