//! Experimental native pipewire-pulse sink-input control.
use bam_core::pulse::PulseSession;
use std::process::ExitCode;
fn usage()->ExitCode {
    eprintln!("Usage: bam-pulse-control list | read <index> | gain <index> <0..1> [--apply] | mute <index> <true|false> [--apply]");
    ExitCode::FAILURE
}
fn main()->ExitCode {
    let args:Vec<String>=std::env::args().skip(1).collect();
    if args.is_empty() {return usage();}
    let command=args[0].as_str();
    let index=if command=="list" && args.len()==1 {None}
        else if args.len()>=2 {match args[1].parse::<u32>(){Ok(i)=>Some(i),Err(_)=>return usage()}}
        else {return usage()};
    let change=match command {
        "list" if args.len()==1=>None,
        "read" if args.len()==2=>None,
        "gain" if args.len()==3 || (args.len()==4 && args[3]=="--apply")=>{
            let Ok(gain)=args[2].parse::<f32>()else{return usage()};
            if !gain.is_finite() || !(0.0..=1.0).contains(&gain){return usage();}
            Some((false,gain))
        },
        "mute" if args.len()==3 || (args.len()==4 && args[3]=="--apply")=>{
            let value=match args[2].as_str(){"true"=>true,"false"=>false,_=>return usage()};
            Some((true,if value{1.}else{0.}))
        },
        _=>return usage(),
    };
    let apply=args.last().is_some_and(|x|x=="--apply");
    if change.is_some() && !apply {
        println!("DRY RUN: PulseAudio-compatible sink input {} ({})",index.unwrap(),command);
        return ExitCode::SUCCESS;
    }
    let mut pulse=match PulseSession::connect() {
        Ok(p)=>p,Err(e)=>{eprintln!("ERR pulse-{e} (pipewire-pulse unavailable)");return ExitCode::FAILURE}
    };
    match command {
        "list"=>match pulse.list(){
            Ok(entries)=>{println!("OK sink-inputs");for x in entries{println!("{} {} {:.6} {}",x.index,x.channels,x.gain,x.mute!=0);}ExitCode::SUCCESS}
            Err(e)=>{eprintln!("ERR pulse-{e}");ExitCode::FAILURE}
        },
        "read"=>match pulse.read(index.unwrap()){
            Ok(x)=>{println!("OK observed-pulse index={} channels={} volume={:.6} mute={}",x.index,x.channels,x.gain,x.mute!=0);ExitCode::SUCCESS}
            Err(e)=>{eprintln!("ERR pulse-{e}");ExitCode::FAILURE}
        },
        "gain"|"mute"=>{
            let (is_mute,v)=change.unwrap();
            let result=if is_mute{pulse.set_mute(index.unwrap(),v!=0.)}
                else{pulse.set_gain(index.unwrap(),v)};
            match result {
                Ok(())=>{println!("OK observed-pulse");ExitCode::SUCCESS},
                Err(e)=>{eprintln!("ERR pulse-{e} (not confirmed)");ExitCode::FAILURE}
            }
        }
        _=>usage()
    }
}
