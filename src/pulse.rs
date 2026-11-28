//! Native libpulse control for PipeWire's PulseAudio compatibility server.
//! No subprocesses. This backend operates on sink-input indices, not PipeWire node IDs.
use std::{ffi::c_void,marker::PhantomData,ptr::NonNull,rc::Rc};
#[repr(C)]
#[derive(Clone,Copy,Debug,Default)]
pub struct SinkInput {
    pub index:u32,
    pub channels:u32,
    pub gain:f32,
    pub mute:i32,
}
#[link(name="bam_pulse_control",kind="static")]
#[link(name="pulse")]
extern "C" {
    fn bam_pa_open(timeout_ms:u32)->*mut c_void;
    fn bam_pa_close(s:*mut c_void);
    fn bam_pa_list(s:*mut c_void,items:*mut SinkInput,capacity:usize,count:*mut usize,timeout_ms:u32)->i32;
    fn bam_pa_read(s:*mut c_void,index:u32,out:*mut SinkInput,timeout_ms:u32)->i32;
    fn bam_pa_set(s:*mut c_void,index:u32,is_mute:i32,value:f32,timeout_ms:u32)->i32;
}
pub struct PulseSession {
    ptr:NonNull<c_void>,
    _single_thread:PhantomData<Rc<()>>,
}
impl PulseSession {
    pub fn connect()->Result<Self,i32> {
        let ptr=NonNull::new(unsafe{bam_pa_open(1200)}).ok_or(21)?;
        Ok(Self{ptr,_single_thread:PhantomData})
    }
    pub fn list(&mut self)->Result<Vec<SinkInput>,i32> {
        let mut buffer=[SinkInput::default();256];
        let mut count=0usize;
        let code=unsafe{bam_pa_list(self.ptr.as_ptr(),buffer.as_mut_ptr(),buffer.len(),&mut count,1000)};
        if code!=0 {return Err(code);}
        if count>buffer.len(){return Err(22);}
        let mut result=buffer[..count].to_vec();
        result.sort_by_key(|x|x.index);
        Ok(result)
    }
    pub fn read(&mut self,index:u32)->Result<SinkInput,i32> {
        let mut result=SinkInput::default();
        let code=unsafe{bam_pa_read(self.ptr.as_ptr(),index,&mut result,1000)};
        if code==0 {Ok(result)} else {Err(code)}
    }
    pub fn set_gain(&mut self,index:u32,gain:f32)->Result<(),i32> {
        if !gain.is_finite() || !(0.0..=1.0).contains(&gain) {return Err(2);}
        let code=unsafe{bam_pa_set(self.ptr.as_ptr(),index,0,gain,1000)};
        if code==0 {Ok(())} else {Err(code)}
    }
    pub fn set_mute(&mut self,index:u32,mute:bool)->Result<(),i32> {
        let code=unsafe{bam_pa_set(self.ptr.as_ptr(),index,1,if mute{1.}else{0.},1000)};
        if code==0 {Ok(())} else {Err(code)}
    }
}
impl Drop for PulseSession {fn drop(&mut self){unsafe{bam_pa_close(self.ptr.as_ptr())}}}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn sink_input_layout_is_c_compatible() {
        assert_eq!(std::mem::size_of::<SinkInput>(),16);
        assert_eq!(std::mem::align_of::<SinkInput>(),4);
    }
}
