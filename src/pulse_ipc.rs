//! Bounded IPC namespace for real pipewire-pulse sink-input control.
#![cfg(feature = "pulse")]
use crate::{engine::Engine, ipc::{self, MAX_LINE}, pulse::{SinkInput, VirtualBus, DualState, MonitorOutput}};
use std::io::{self, BufRead, Write};

#[derive(Clone,Debug,PartialEq)]
pub enum PulseCommand { List, Busses, DualStart, DualStop, DualStatus, MonitorAttach(String), MonitorDetach, MonitorStatus, Read(u32), Gain(u32,f32), Mute(u32,bool), Route(u32,VirtualBus) }
pub fn allowed_output_name(s:&str)->bool {
    let ascii=s.as_bytes();
    (15..160).contains(&ascii.len()) &&
    (s.starts_with("alsa_output.")||s.starts_with("bluez_output.")) &&
    ascii.iter().all(|b|b.is_ascii_alphanumeric()||matches!(*b,b'_'|b'-'|b'.'|b':'))
}
fn monitor_message(x:&MonitorOutput)->String {
    match x.name(){
        Some(name)=>format!("OK monitor sink={} module={} sink_name={name}",x.sink_index,x.module_id),
        None=>format!("ERR pulse-15"),
    }
}
fn dual_message(x:&DualState)->String {
    let mut message=format!("OK dual monitor={} stream={} bridge={}",
                            x.monitor_sink,x.stream_sink,x.bridge_module);
    if let Some((monitor,stream))=x.names(){
        message.push_str(&format!(" monitor_name={monitor} stream_name={stream}"));
    }
    message
}
pub trait PulseControl {
    fn list(&mut self)->Result<Vec<SinkInput>,i32>;
    fn read(&mut self,index:u32)->Result<SinkInput,i32>;
    fn gain(&mut self,index:u32,gain:f32)->Result<(),i32>;
    fn mute(&mut self,index:u32,mute:bool)->Result<(),i32>;
    fn bus_index(&mut self,_bus:VirtualBus)->Result<u32,i32>{Err(23)}
    fn route(&mut self,_index:u32,_bus:VirtualBus)->Result<u32,i32>{Err(23)}
    fn dual_start(&mut self)->Result<DualState,i32>{Err(23)}
    fn dual_stop(&mut self)->Result<(),i32>{Err(23)}
    fn dual_status(&mut self)->Result<DualState,i32>{Err(23)}
    fn monitor_attach(&mut self,_name:&str)->Result<MonitorOutput,i32>{Err(23)}
    fn monitor_detach(&mut self)->Result<(),i32>{Err(23)}
    fn monitor_status(&mut self)->Result<MonitorOutput,i32>{Err(23)}
}
pub fn parse_pulse(input:&str)->Option<PulseCommand> {
    let mut p=input.split_whitespace();
    if p.next()? != "pulse" {return None;}
    let op=p.next()?;
    if op=="list" && p.next().is_none(){return Some(PulseCommand::List);}
    if op=="busses" && p.next().is_none(){return Some(PulseCommand::Busses);}
    if op=="monitor" {
        let action=p.next()?;
        return match action {
            "status" if p.next().is_none()=>Some(PulseCommand::MonitorStatus),
            "detach" if p.next().is_none()=>Some(PulseCommand::MonitorDetach),
            "attach"=>{
                let name=p.next()?;
                if !allowed_output_name(name)||p.next().is_some(){return None;}
                Some(PulseCommand::MonitorAttach(name.into()))
            },
            _=>None,
        };
    }
    if op=="dual" {
        let action=p.next()?;
        if p.next().is_some(){return None;}
        return match action {
            "start"=>Some(PulseCommand::DualStart),
            "stop"=>Some(PulseCommand::DualStop),
            "status"=>Some(PulseCommand::DualStatus),
            _=>None,
        };
    }
    let index=p.next()?.parse::<u32>().ok()?;
    match op {
        "route"=>{
            let bus=VirtualBus::parse(p.next()?)?;
            if p.next().is_some(){return None;}
            Some(PulseCommand::Route(index,bus))
        },
        "read" if p.next().is_none()=>Some(PulseCommand::Read(index)),
        "gain"=>{
            let gain=p.next()?.parse::<f32>().ok()?;
            if p.next().is_some()||!gain.is_finite()||!(0.0..=1.0).contains(&gain){return None;}
            Some(PulseCommand::Gain(index,gain))
        },
        "mute"=>{
            let mute=match p.next()?{"true"=>true,"false"=>false,_=>return None};
            if p.next().is_some(){return None;}
            Some(PulseCommand::Mute(index,mute))
        },_=>None,
    }
}
pub fn serve_one_pulse<R:BufRead,W:Write,T:PulseControl>(
    input:&mut R,out:&mut W,engine:&mut Engine,pulse:&mut T
)->io::Result<()> {
    use std::io::Read;
    let mut frame=Vec::with_capacity(256);
    input.take((MAX_LINE+1) as u64).read_until(b'\n',&mut frame)?;
    if frame.len()>MAX_LINE||frame.last()!=Some(&b'\n') {
        return out.write_all(b"ERR frame\n");
    }
    let command=match std::str::from_utf8(&frame[..frame.len()-1]){
        Ok(s)=>s,Err(_)=>return out.write_all(b"ERR utf8\n"),
    };
    if let Some(cmd)=parse_pulse(command){
        return match cmd {
            PulseCommand::MonitorAttach(name)=>match pulse.monitor_attach(&name){
                Ok(x)=>writeln!(out,"{}",monitor_message(&x)),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::MonitorDetach=>match pulse.monitor_detach(){
                Ok(())=>out.write_all(b"OK monitor-detached\n"),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::MonitorStatus=>match pulse.monitor_status(){
                Ok(x)=>writeln!(out,"{}",monitor_message(&x)),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::DualStart=>match pulse.dual_start(){
                Ok(x)=>writeln!(out,"{}",dual_message(&x)),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::DualStop=>match pulse.dual_stop(){
                Ok(())=>out.write_all(b"OK dual-stopped\n"),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::DualStatus=>match pulse.dual_status(){
                Ok(x)=>writeln!(out,"{}",dual_message(&x)),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::Busses=>{
                match pulse.bus_index(VirtualBus::Monitor) {
                    Err(code)=>writeln!(out,"ERR pulse-{code}"),
                    Ok(monitor)=>match pulse.bus_index(VirtualBus::Stream){
                        Err(code)=>writeln!(out,"ERR pulse-{code}"),
                        Ok(stream)=>writeln!(out,"OK busses monitor={monitor} stream={stream}"),
                    }
                }
            },
            PulseCommand::Route(index,bus)=>match pulse.route(index,bus){
                Ok(sink)=>writeln!(out,"OK observed-route sink={sink}"),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::List=>match pulse.list(){
                Ok(items)=>{
                    write!(out,"OK sink-inputs")?;
                    for item in items{write!(out," {}",item.index)?;}
                    out.write_all(b"\n")
                },
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::Read(index)=>match pulse.read(index){
                Ok(x)=>writeln!(out,"OK observed-pulse index={} channels={} volume={:.6} mute={}",
                               x.index,x.channels,x.gain,x.mute!=0),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::Gain(index,gain)=>match pulse.gain(index,gain){
                Ok(())=>out.write_all(b"OK observed-pulse\n"),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
            PulseCommand::Mute(index,mute)=>match pulse.mute(index,mute){
                Ok(())=>out.write_all(b"OK observed-pulse\n"),
                Err(code)=>writeln!(out,"ERR pulse-{code}"),
            },
        }
    }
    if command=="pulse"||command.starts_with("pulse ") {
        return out.write_all(b"ERR pulse-command\n");
    }
    ipc::serve_one(&mut &frame[..],out,engine)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn info()->SinkInput{SinkInput{index:11,channels:2,gain:0.4,mute:1}}
    #[derive(Default)]
    struct Mock {gain:Option<f32>,mute:Option<bool>,route:Option<(u32,VirtualBus)>,dual:bool,physical:Option<String>,fail:bool}
    impl PulseControl for Mock {
        fn list(&mut self)->Result<Vec<SinkInput>,i32>{if self.fail{Err(21)}else{Ok(vec![info()])}}
        fn read(&mut self,_index:u32)->Result<SinkInput,i32>{if self.fail{Err(21)}else{Ok(info())}}
        fn gain(&mut self,_index:u32,v:f32)->Result<(),i32>{self.gain=Some(v);if self.fail{Err(21)}else{Ok(())}}
        fn mute(&mut self,_index:u32,v:bool)->Result<(),i32>{self.mute=Some(v);if self.fail{Err(21)}else{Ok(())}}
        fn monitor_attach(&mut self,name:&str)->Result<MonitorOutput,i32>{
            if self.fail{return Err(21);}
            if !self.dual{return Err(18);}
            if self.physical.is_some(){return Err(17);}
            self.physical=Some(name.to_owned());
            self.monitor_status()
        }
        fn monitor_detach(&mut self)->Result<(),i32>{
            if self.fail{return Err(21);}
            if self.physical.take().is_some(){Ok(())}else{Err(18)}
        }
        fn monitor_status(&mut self)->Result<MonitorOutput,i32>{
            if self.fail{return Err(21);}
            let name=self.physical.as_ref().ok_or(18)?;
            let mut x=MonitorOutput{sink_index:22,module_id:33,..MonitorOutput::default()};
            x.sink_name[..name.len()].copy_from_slice(name.as_bytes());
            Ok(x)
        }
        fn dual_start(&mut self)->Result<DualState,i32>{
            if self.fail{return Err(21);}
            if self.dual{return Err(17);}
            self.dual=true;
            Ok(DualState{monitor_sink:7,stream_sink:8,bridge_module:9,..DualState::default()})
        }
        fn dual_status(&mut self)->Result<DualState,i32>{
            if self.fail{return Err(21);}
            if !self.dual{return Err(18);}
            Ok(DualState{monitor_sink:7,stream_sink:8,bridge_module:9,..DualState::default()})
        }
        fn dual_stop(&mut self)->Result<(),i32>{
            if self.fail{return Err(21);}
            if !self.dual{return Err(18);}
            self.dual=false;
            self.physical=None;
            Ok(())
        }
        fn bus_index(&mut self,bus:VirtualBus)->Result<u32,i32>{
            if self.fail{Err(21)}else{Ok(if bus==VirtualBus::Monitor{7}else{8})}
        }
        fn route(&mut self,index:u32,bus:VirtualBus)->Result<u32,i32>{
            self.route=Some((index,bus));
            if self.fail{Err(21)}else{Ok(if bus==VirtualBus::Monitor{7}else{8})}
        }
    }
    fn ask(m:&mut Mock,msg:&str)->String {
        let mut engine=Engine::default();
        let mut result=Vec::new();
        let frame=format!("{msg}\n");
        serve_one_pulse(&mut frame.as_bytes(),&mut result,&mut engine,m).unwrap();
        String::from_utf8(result).unwrap()
    }
    #[test]fn parser_rejects_invalid(){
        assert!(parse_pulse("pulse gain 11 NaN").is_none());
        assert!(parse_pulse("pulse gain 11 1.2").is_none());
        assert!(parse_pulse("pulse mute 11 maybe").is_none());
        assert!(parse_pulse("pulse list trailing").is_none());
        assert_eq!(parse_pulse("pulse mute 11 true"),Some(PulseCommand::Mute(11,true)));
        assert_eq!(parse_pulse("pulse route 11 monitor"),Some(PulseCommand::Route(11,VirtualBus::Monitor)));
        assert!(parse_pulse("pulse route 11 hardware").is_none());
        assert!(parse_pulse("pulse route 11 monitor extra").is_none());
        assert_eq!(parse_pulse("pulse busses"),Some(PulseCommand::Busses));
        assert_eq!(parse_pulse("pulse dual start"),Some(PulseCommand::DualStart));
        assert_eq!(parse_pulse("pulse dual stop"),Some(PulseCommand::DualStop));
        assert_eq!(parse_pulse("pulse dual status"),Some(PulseCommand::DualStatus));
        assert!(parse_pulse("pulse dual start more").is_none());
        assert!(parse_pulse("pulse dual restart").is_none());
        assert_eq!(parse_pulse("pulse monitor status"),Some(PulseCommand::MonitorStatus));
        assert_eq!(parse_pulse("pulse monitor detach"),Some(PulseCommand::MonitorDetach));
        assert_eq!(parse_pulse("pulse monitor attach alsa_output.usb-G435"),
            Some(PulseCommand::MonitorAttach("alsa_output.usb-G435".into())));
        for wrong in ["pulse monitor attach bam_stream","pulse monitor attach alsa_output.test\\evil",
                      "pulse monitor attach alsa_output.test;ls",
                      "pulse monitor attach alsa_output.test extra","pulse monitor attach /dev/audio"]{
            assert!(parse_pulse(wrong).is_none(),"{wrong}");
        }
    }
    #[test]fn real_namespaced_roundtrip(){
        let mut m=Mock::default();
        assert_eq!(ask(&mut m,"pulse list"),"OK sink-inputs 11\n");
        assert_eq!(ask(&mut m,"pulse read 11"),
            "OK observed-pulse index=11 channels=2 volume=0.400000 mute=true\n");
        assert_eq!(ask(&mut m,"pulse gain 11 0.5"),"OK observed-pulse\n");
        assert_eq!(m.gain,Some(0.5));
        assert_eq!(ask(&mut m,"pulse mute 11 false"),"OK observed-pulse\n");
        assert_eq!(m.mute,Some(false));
        assert_eq!(ask(&mut m,"pulse busses"),"OK busses monitor=7 stream=8\n");
        assert_eq!(ask(&mut m,"pulse route 11 stream"),"OK observed-route sink=8\n");
        assert_eq!(m.route,Some((11,VirtualBus::Stream)));
        assert_eq!(ask(&mut m,"pulse dual status"),"ERR pulse-18\n");
        assert_eq!(ask(&mut m,"pulse dual start"),"OK dual monitor=7 stream=8 bridge=9\n");
        assert_eq!(ask(&mut m,"pulse monitor status"),"ERR pulse-18\n");
        assert_eq!(ask(&mut m,"pulse monitor attach alsa_output.G435"),
            "OK monitor sink=22 module=33 sink_name=alsa_output.G435\n");
        assert_eq!(ask(&mut m,"pulse monitor status"),
            "OK monitor sink=22 module=33 sink_name=alsa_output.G435\n");
        assert_eq!(ask(&mut m,"pulse monitor attach alsa_output.G435"),"ERR pulse-17\n");
        assert_eq!(ask(&mut m,"pulse monitor detach"),"OK monitor-detached\n");
        assert_eq!(ask(&mut m,"pulse monitor detach"),"ERR pulse-18\n");
        assert_eq!(ask(&mut m,"pulse dual start"),"ERR pulse-17\n");
        assert_eq!(ask(&mut m,"pulse dual status"),"OK dual monitor=7 stream=8 bridge=9\n");
        assert_eq!(ask(&mut m,"pulse dual stop"),"OK dual-stopped\n");
        assert_eq!(ask(&mut m,"pulse dual stop"),"ERR pulse-18\n");
    }
    #[test]fn successful_dual_message_includes_runtime_names(){
        let mut x=DualState{monitor_sink:13,stream_sink:19,bridge_module:4,..DualState::default()};
        let a=b"bam_rust_124_monitor";
        let b=b"bam_rust_124_stream";
        x.monitor_name[..a.len()].copy_from_slice(a);
        x.stream_name[..b.len()].copy_from_slice(b);
        assert_eq!(dual_message(&x),
            "OK dual monitor=13 stream=19 bridge=4 monitor_name=bam_rust_124_monitor stream_name=bam_rust_124_stream");
    }
    #[test]fn failure_is_not_success(){
        let mut m=Mock{fail:true,..Default::default()};
        assert_eq!(ask(&mut m,"pulse gain 11 0.1"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse list"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse read 11"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse route 11 monitor"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse dual start"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse dual status"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse monitor attach alsa_output.G435"),"ERR pulse-21\n");
        assert_eq!(ask(&mut m,"pulse monitor status"),"ERR pulse-21\n");
    }
    #[test]fn unknown_request_does_not_execute(){
        let mut m=Mock::default();
        assert_eq!(ask(&mut m,"pulse gain 11 NaN"),"ERR pulse-command\n");
        assert!(m.gain.is_none());
    }
}
