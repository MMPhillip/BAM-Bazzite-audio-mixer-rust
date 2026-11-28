//! Native libpulse control for PipeWire's PulseAudio compatibility server.
//! No subprocesses. This backend operates on sink-input indices, not PipeWire node IDs.
use std::{ffi::{c_void,CString},marker::PhantomData,ptr::NonNull,rc::Rc,time::Instant};
use crate::{recovery::RetrySchedule,pulse_ipc::PulseControl};
#[repr(C)]
#[derive(Clone,Copy,Debug,Default)]
pub struct SinkInput {
    pub index:u32,
    pub channels:u32,
    pub gain:f32,
    pub mute:i32,
}
#[repr(C)]
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub struct DualState {
    pub monitor_sink:u32,
    pub stream_sink:u32,
    pub bridge_module:u32,
    pub monitor_name:[u8;96],
    pub stream_name:[u8;96],
}
impl Default for DualState {
    fn default()->Self {
        Self{monitor_sink:0,stream_sink:0,bridge_module:0,
             monitor_name:[0u8;96],stream_name:[0u8;96]}
    }
}
impl DualState {
    pub fn names(&self)->Option<(&str,&str)> {
        fn decode(bytes:&[u8])->Option<&str> {
            let end=bytes.iter().position(|&b|b==0)?;
            std::str::from_utf8(&bytes[..end]).ok()
        }
        let monitor=decode(&self.monitor_name)?;
        let stream=decode(&self.stream_name)?;
        if monitor.is_empty()||stream.is_empty(){None}else{Some((monitor,stream))}
    }
}
#[repr(C)]
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub struct MonitorOutput {
    pub sink_index:u32,
    pub module_id:u32,
    pub sink_name:[u8;160],
}
impl Default for MonitorOutput {
    fn default()->Self{Self{sink_index:0,module_id:0,sink_name:[0;160]}}
}
impl MonitorOutput {
    pub fn name(&self)->Option<&str>{
        let n=self.sink_name.iter().position(|&b|b==0)?;
        std::str::from_utf8(&self.sink_name[..n]).ok().filter(|x|!x.is_empty())
    }
}
#[link(name="bam_pulse_control",kind="static")]
#[link(name="pulse")]
extern "C" {
    fn bam_pa_open(timeout_ms:u32)->*mut c_void;
    fn bam_pa_close(s:*mut c_void);
    fn bam_pa_list(s:*mut c_void,items:*mut SinkInput,capacity:usize,count:*mut usize,timeout_ms:u32)->i32;
    fn bam_pa_read(s:*mut c_void,index:u32,out:*mut SinkInput,timeout_ms:u32)->i32;
    fn bam_pa_set(s:*mut c_void,index:u32,is_mute:i32,value:f32,timeout_ms:u32)->i32;
    fn bam_pa_bus_index(s:*mut c_void,bus:u32,index:*mut u32,timeout_ms:u32)->i32;
    fn bam_pa_route(s:*mut c_void,index:u32,bus:u32,observed_sink:*mut u32,timeout_ms:u32)->i32;
    fn bam_pa_dual_start(s:*mut c_void,info:*mut DualState,timeout_ms:u32)->i32;
    fn bam_pa_dual_stop(s:*mut c_void,timeout_ms:u32)->i32;
    fn bam_pa_dual_status(s:*mut c_void,info:*mut DualState,timeout_ms:u32)->i32;
    fn bam_pa_monitor_attach(s:*mut c_void,target:*const std::ffi::c_char,output:*mut MonitorOutput,timeout_ms:u32)->i32;
    fn bam_pa_monitor_detach(s:*mut c_void,timeout_ms:u32)->i32;
    fn bam_pa_monitor_status(s:*mut c_void,output:*mut MonitorOutput,timeout_ms:u32)->i32;
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum VirtualBus { Monitor, Stream }
impl VirtualBus {
    pub fn parse(input:&str)->Option<Self> {
        match input { "monitor"=>Some(Self::Monitor), "stream"=>Some(Self::Stream), _=>None }
    }
    pub fn code(self)->u32 {match self{Self::Monitor=>0,Self::Stream=>1}}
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
    pub fn bus_index(&mut self,bus:VirtualBus)->Result<u32,i32> {
        let mut index=0u32;
        let code=unsafe{bam_pa_bus_index(self.ptr.as_ptr(),bus.code(),&mut index,1000)};
        if code==0{Ok(index)}else{Err(code)}
    }
    pub fn route(&mut self,index:u32,bus:VirtualBus)->Result<u32,i32> {
        let mut observed=0u32;
        let code=unsafe{bam_pa_route(self.ptr.as_ptr(),index,bus.code(),&mut observed,1000)};
        if code==0{Ok(observed)}else{Err(code)}
    }
    pub fn dual_start(&mut self)->Result<DualState,i32> {
        let mut info=DualState::default();
        let code=unsafe{bam_pa_dual_start(self.ptr.as_ptr(),&mut info,1000)};
        if code==0{Ok(info)}else{Err(code)}
    }
    pub fn dual_stop(&mut self)->Result<(),i32> {
        let code=unsafe{bam_pa_dual_stop(self.ptr.as_ptr(),1000)};
        if code==0{Ok(())}else{Err(code)}
    }
    pub fn dual_status(&mut self)->Result<DualState,i32> {
        let mut info=DualState::default();
        let code=unsafe{bam_pa_dual_status(self.ptr.as_ptr(),&mut info,1000)};
        if code==0{Ok(info)}else{Err(code)}
    }
    pub fn monitor_attach(&mut self,name:&str)->Result<MonitorOutput,i32>{
        let c_name=CString::new(name).map_err(|_|2)?;
        let mut result=MonitorOutput::default();
        let code=unsafe{bam_pa_monitor_attach(self.ptr.as_ptr(),c_name.as_ptr(),&mut result,1000)};
        if code==0{Ok(result)}else{Err(code)}
    }
    pub fn monitor_detach(&mut self)->Result<(),i32>{
        let code=unsafe{bam_pa_monitor_detach(self.ptr.as_ptr(),1000)};
        if code==0{Ok(())}else{Err(code)}
    }
    pub fn monitor_status(&mut self)->Result<MonitorOutput,i32>{
        let mut result=MonitorOutput::default();
        let code=unsafe{bam_pa_monitor_status(self.ptr.as_ptr(),&mut result,1000)};
        if code==0{Ok(result)}else{Err(code)}
    }
}
impl Drop for PulseSession {fn drop(&mut self){unsafe{bam_pa_close(self.ptr.as_ptr())}}}
impl PulseControl for PulseSession {
    fn list(&mut self)->Result<Vec<SinkInput>,i32> {PulseSession::list(self)}
    fn read(&mut self,id:u32)->Result<SinkInput,i32> {PulseSession::read(self,id)}
    fn gain(&mut self,id:u32,value:f32)->Result<(),i32> {self.set_gain(id,value)}
    fn mute(&mut self,id:u32,value:bool)->Result<(),i32> {self.set_mute(id,value)}
    fn bus_index(&mut self,bus:VirtualBus)->Result<u32,i32>{PulseSession::bus_index(self,bus)}
    fn route(&mut self,id:u32,bus:VirtualBus)->Result<u32,i32>{PulseSession::route(self,id,bus)}
    fn dual_start(&mut self)->Result<DualState,i32>{PulseSession::dual_start(self)}
    fn dual_stop(&mut self)->Result<(),i32>{PulseSession::dual_stop(self)}
    fn dual_status(&mut self)->Result<DualState,i32>{PulseSession::dual_status(self)}
    fn monitor_attach(&mut self,name:&str)->Result<MonitorOutput,i32>{PulseSession::monitor_attach(self,name)}
    fn monitor_detach(&mut self)->Result<(),i32>{PulseSession::monitor_detach(self)}
    fn monitor_status(&mut self)->Result<MonitorOutput,i32>{PulseSession::monitor_status(self)}
}
/// Single-threaded persistent libpulse connection with bounded retries.
/// Never replays a failed write; success requires readback inside libpulse.
pub struct ResilientPulse {
    session:Option<PulseSession>,
    retry:RetrySchedule,
    since:Instant,
    next_heartbeat:u64,
}
impl Default for ResilientPulse{fn default()->Self{Self::new()}}
impl ResilientPulse{
    pub fn new()->Self{
        Self{session:None,retry:RetrySchedule::default(),since:Instant::now(),next_heartbeat:0}
    }
    fn millis(&self)->u64{
        self.since.elapsed().as_millis().min(u64::MAX as u128) as u64
    }
    fn fault(&mut self){
        self.session=None;
        self.retry.failed(self.millis());
    }
    fn fatal(code:i32)->bool{matches!(code,1|5|8|9|21)}
    fn track_error(&mut self,error:i32){if Self::fatal(error){self.fault();}}
    pub fn maintain(&mut self){
        let now=self.millis();
        if let Some(session)=self.session.as_mut(){
            if now>=self.next_heartbeat{
                if session.list().is_err(){self.fault();return;}
                self.next_heartbeat=now.saturating_add(5000);
            }
            return;
        }
        if !self.retry.ready(now){return;}
        match PulseSession::connect(){
            Ok(p)=>{
                self.session=Some(p);
                self.retry.recovered();
                self.next_heartbeat=self.millis().saturating_add(5000);
            },
            Err(_)=>self.retry.failed(self.millis()),
        }
    }
}
impl PulseControl for ResilientPulse {
    fn monitor_attach(&mut self,name:&str)->Result<MonitorOutput,i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.monitor_attach(name);
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn monitor_detach(&mut self)->Result<(),i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.monitor_detach();
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn monitor_status(&mut self)->Result<MonitorOutput,i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.monitor_status();
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn dual_start(&mut self)->Result<DualState,i32> {
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.dual_start();
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn dual_stop(&mut self)->Result<(),i32> {
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.dual_stop();
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn dual_status(&mut self)->Result<DualState,i32> {
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.dual_status();
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn bus_index(&mut self,bus:VirtualBus)->Result<u32,i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.bus_index(bus);
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn route(&mut self,id:u32,bus:VirtualBus)->Result<u32,i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.route(id,bus);
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn list(&mut self)->Result<Vec<SinkInput>,i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.list();
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn read(&mut self,id:u32)->Result<SinkInput,i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.read(id);
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn gain(&mut self,id:u32,v:f32)->Result<(),i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.set_gain(id,v);
        if let Err(code)=result{self.track_error(code);}
        result
    }
    fn mute(&mut self,id:u32,v:bool)->Result<(),i32>{
        self.maintain();
        let Some(s)=self.session.as_mut()else{return Err(21)};
        let result=s.set_mute(id,v);
        if let Err(code)=result{self.track_error(code);}
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn bus_selection_is_strict() {
        assert_eq!(VirtualBus::parse("monitor"),Some(VirtualBus::Monitor));
        assert_eq!(VirtualBus::parse("stream"),Some(VirtualBus::Stream));
        assert_eq!(VirtualBus::parse("Speakers"),None);
        assert_eq!(VirtualBus::Monitor.code(),0);
        assert_eq!(VirtualBus::Stream.code(),1);
    }
    #[test] fn dual_state_layout_is_c_compatible() {
        assert_eq!(std::mem::size_of::<DualState>(),204);
        assert_eq!(std::mem::align_of::<DualState>(),4);
    }
    #[test]fn monitor_output_layout_and_encoding(){
        assert_eq!(std::mem::size_of::<MonitorOutput>(),168);
        assert_eq!(std::mem::align_of::<MonitorOutput>(),4);
        let mut o=MonitorOutput::default();
        assert_eq!(o.name(),None);
        let src=b"alsa_output.test";
        o.sink_name[..src.len()].copy_from_slice(src);
        assert_eq!(o.name(),Some("alsa_output.test"));
    }
    #[test] fn dual_name_is_safely_decoded() {
        let mut state=DualState::default();
        assert_eq!(state.names(),None);
        state.monitor_name[..11].copy_from_slice(b"bam_monitor");
        state.stream_name[..10].copy_from_slice(b"bam_stream");
        assert_eq!(state.names(),Some(("bam_monitor","bam_stream")));
    }
    #[test] fn sink_input_layout_is_c_compatible() {
        assert_eq!(std::mem::size_of::<SinkInput>(),16);
        assert_eq!(std::mem::align_of::<SinkInput>(),4);
    }
}
