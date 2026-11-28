//! Local Pulse daemon client. Never calls pactl; physical monitor output is opt-in.
use bam_core::pulse_ipc::allowed_output_name;
use std::{env,io::{self,BufRead,BufReader,Write},os::unix::net::UnixStream,
          path::PathBuf,time::Duration};

fn request(args:&[String])->Result<String,&'static str>{
    let p:Vec<&str>=args.iter().map(String::as_str).collect();
    match p.as_slice() {
        ["list"]=>Ok("pulse list".into()),
        ["busses"]=>Ok("pulse busses".into()),
        ["dual", op @ ("start"|"stop"|"status")]=>Ok(format!("pulse dual {op}")),
        ["obs-source"]=>Ok("pulse dual status".into()),
        ["monitor", op @ ("status"|"detach")]=>Ok(format!("pulse monitor {op}")),
        ["monitor","attach",name] if allowed_output_name(name)=>
            Ok(format!("pulse monitor attach {name}")),
        ["read",id] if id.parse::<u32>().is_ok()=>Ok(format!("pulse read {id}")),
        ["route",id,bus @ ("monitor"|"stream")] if id.parse::<u32>().is_ok()=>
            Ok(format!("pulse route {id} {bus}")),
        ["gain",id,v] if id.parse::<u32>().is_ok() &&
                           v.parse::<f32>().is_ok_and(|n|n.is_finite()&&(0.0..=1.0).contains(&n))=>
            Ok(format!("pulse gain {id} {v}")),
        ["mute",id,m @ ("true"|"false")] if id.parse::<u32>().is_ok()=>
            Ok(format!("pulse mute {id} {m}")),
        _=>Err("Usage: bamctl list | busses | dual start|status|stop | obs-source | monitor attach PHYSICAL_SINK | monitor status|detach | read ID | route ID monitor|stream | gain ID 0..1 | mute ID true|false"),
    }
}
fn obs_source_from_status(status:&str)->Result<String,&'static str>{
    if !status.starts_with("OK dual "){return Err("Dual Mix is not active");}
    let name=status.split_whitespace().find_map(|part|part.strip_prefix("stream_name="))
        .ok_or("dual status has no Stream device name")?;
    if name.len()>120 || name.is_empty() ||
       !name.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'-'|b'.')){
        return Err("invalid Stream device name");
    }
    Ok(format!("{name}.monitor"))
}
fn main()->Result<(),Box<dyn std::error::Error>>{
    let args:Vec<String>=env::args().skip(1).collect();
    if args.as_slice()==["--help"] || args.is_empty(){
        println!("{}",request(&[]).unwrap_err());
        return Ok(());
    }
    let line=request(&args)?;
    let runtime=env::var_os("XDG_RUNTIME_DIR")
        .ok_or("XDG_RUNTIME_DIR not set")?;
    let socket=PathBuf::from(runtime).join("bam-rust-pulse-alpha/control.sock");
    let mut stream=UnixStream::connect(&socket)?;
    stream.set_read_timeout(Some(Duration::from_secs(12)))?;
    stream.set_write_timeout(Some(Duration::from_secs(3)))?;
    stream.write_all(line.as_bytes())?;
    stream.write_all(b"\n")?;
    let mut response=String::new();
    BufReader::new(stream).read_line(&mut response)?;
    if response.starts_with("OK ") {
        if args.as_slice()==["obs-source"] {
            println!("{}",obs_source_from_status(&response)?);
        } else {
            print!("{response}");
        }
        Ok(())
    } else {
        let message=if response.is_empty(){"no daemon response"}else{response.trim()};
        Err(Box::new(io::Error::other(message.to_owned())))
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    fn req(a:&[&str])->Result<String,&'static str>{
        request(&a.iter().map(|x|x.to_string()).collect::<Vec<_>>())
    }
    #[test]fn accepts_safe_commands(){
        assert_eq!(req(&["dual","start"]).unwrap(),"pulse dual start");
        assert_eq!(req(&["dual","stop"]).unwrap(),"pulse dual stop");
        assert_eq!(req(&["route","42","monitor"]).unwrap(),"pulse route 42 monitor");
        assert_eq!(req(&["gain","42","0.4"]).unwrap(),"pulse gain 42 0.4");
        assert_eq!(req(&["obs-source"]).unwrap(),"pulse dual status");
        assert_eq!(req(&["monitor","status"]).unwrap(),"pulse monitor status");
        assert_eq!(req(&["monitor","detach"]).unwrap(),"pulse monitor detach");
        assert_eq!(req(&["monitor","attach","alsa_output.usb-Logitech_G435"]).unwrap(),
                   "pulse monitor attach alsa_output.usb-Logitech_G435");
        assert_eq!(obs_source_from_status(
            "OK dual monitor=1 stream=2 bridge=3 monitor_name=bam_rust_2_monitor stream_name=bam_rust_2_stream"
        ).unwrap(),"bam_rust_2_stream.monitor");
    }
    #[test]fn rejects_bad_requests(){
        assert!(req(&["dual","start","again"]).is_err());
        assert!(req(&["route","42","alsa_output"]).is_err());
        assert!(req(&["route","bad","monitor"]).is_err());
        assert!(req(&["gain","42","NaN"]).is_err());
        assert!(req(&["gain","42","1.3"]).is_err());
        assert!(req(&["mute","42","yes"]).is_err());
        assert!(req(&["monitor","attach","bam_stream"]).is_err());
        assert!(req(&["monitor","attach","alsa_output.test;rm"]).is_err());
        assert!(req(&["monitor","attach","alsa_output.invalid","other"]).is_err());
        assert!(obs_source_from_status("OK dual monitor=2 stream=3").is_err());
        assert!(obs_source_from_status("ERR pulse-18").is_err());
    }
}
