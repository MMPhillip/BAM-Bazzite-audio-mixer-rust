//! Local Pulse daemon client. Never calls pactl or selects physical sinks.
use std::{env,io::{self,BufRead,BufReader,Write},os::unix::net::UnixStream,
          path::PathBuf,time::Duration};

fn request(args:&[String])->Result<String,&'static str>{
    let p:Vec<&str>=args.iter().map(String::as_str).collect();
    match p.as_slice() {
        ["list"]=>Ok("pulse list".into()),
        ["busses"]=>Ok("pulse busses".into()),
        ["dual", op @ ("start"|"stop"|"status")]=>Ok(format!("pulse dual {op}")),
        ["read",id] if id.parse::<u32>().is_ok()=>Ok(format!("pulse read {id}")),
        ["route",id,bus @ ("monitor"|"stream")] if id.parse::<u32>().is_ok()=>
            Ok(format!("pulse route {id} {bus}")),
        ["gain",id,v] if id.parse::<u32>().is_ok() &&
                           v.parse::<f32>().is_ok_and(|n|n.is_finite()&&(0.0..=1.0).contains(&n))=>
            Ok(format!("pulse gain {id} {v}")),
        ["mute",id,m @ ("true"|"false")] if id.parse::<u32>().is_ok()=>
            Ok(format!("pulse mute {id} {m}")),
        _=>Err("Usage: bamctl list | busses | dual start|status|stop | read ID | route ID monitor|stream | gain ID 0..1 | mute ID true|false"),
    }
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
        print!("{response}");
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
    }
    #[test]fn rejects_bad_requests(){
        assert!(req(&["dual","start","again"]).is_err());
        assert!(req(&["route","42","alsa_output"]).is_err());
        assert!(req(&["route","bad","monitor"]).is_err());
        assert!(req(&["gain","42","NaN"]).is_err());
        assert!(req(&["gain","42","1.3"]).is_err());
        assert!(req(&["mute","42","yes"]).is_err());
    }
}
