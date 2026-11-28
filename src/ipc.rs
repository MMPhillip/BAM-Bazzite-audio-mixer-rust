//! Local, bounded, line-oriented control protocol. Model only, not audio confirmation.
use crate::{Bus, control::Command, engine::Engine};
use std::io::{self, BufRead, Write};
pub const MAX_LINE: usize = 4096;
fn bus(s: &str) -> Option<Bus> { match s { "monitor"=>Some(Bus::Monitor), "stream"=>Some(Bus::Stream), _=>None } }
pub fn parse(s: &str) -> Option<Command> {
    let mut p=s.splitn(3,' '); let op=p.next()?; let id=p.next()?.parse().ok()?;
    let tail=p.next();
    match op {
        "add"=>Some(Command::Add(id,tail.filter(|s| !s.trim().is_empty())?.into())),
        "assign"=>Some(Command::Assign(id,tail.filter(|s| !s.trim().is_empty())?.into())),
        "remove" if tail.is_none()=>Some(Command::Remove(id)),
        "gain" | "mute"=> { let (b,v)=tail?.split_once(' ')?; let b=bus(b)?;
            if op=="gain" { let v:f32=v.parse().ok()?; if !v.is_finite() || !(0.0..=1.0).contains(&v) {return None;} Some(Command::Gain(id,b,v)) }
            else { Some(Command::Mute(id,b,match v {"true"=>true,"false"=>false,_=>return None})) }
        }, _=>None
    }
}
pub fn serve_one<R: BufRead,W: Write>(r:&mut R,w:&mut W,e:&mut Engine)->io::Result<()> {
    use std::io::Read;
    let mut bytes=Vec::with_capacity(256);
    r.take((MAX_LINE+1) as u64).read_until(b'\n', &mut bytes)?;
    if bytes.len()>MAX_LINE || bytes.last()!=Some(&b'\n') { return w.write_all(b"ERR frame\n"); }
    let s=match std::str::from_utf8(&bytes[..bytes.len()-1]) {Ok(s)=>s,Err(_)=>return w.write_all(b"ERR utf8\n")};
    if s=="ping" {return w.write_all(b"OK model-only\n");}
    match parse(s) {Some(c) if e.command(c.clone())=>w.write_all(b"OK model-only\n"),Some(_)=>w.write_all(b"ERR rejected\n"),None=>w.write_all(b"ERR command\n")}
}
#[cfg(test)] mod tests {
 use super::*;
 #[test] fn invalid_gain(){assert!(parse("gain 1 monitor NaN").is_none());assert!(parse("gain 1 monitor 2").is_none());}
 #[test] fn model_roundtrip(){let mut e=Engine::default();let mut out=Vec::new();serve_one(&mut &b"add 1 Music\n"[..],&mut out,&mut e).unwrap();assert_eq!(out,b"OK model-only\n");assert!(e.command(Command::Assign(1,"app".into())));}
 #[test] fn oversized(){let mut e=Engine::default();let mut out=Vec::new();serve_one(&mut &vec![b'a';MAX_LINE+2][..],&mut out,&mut e).unwrap();assert_eq!(out,b"ERR frame\n");}
}


/// Native node commands intentionally use a separate namespace from virtual-channel commands.
#[derive(Debug, Clone, PartialEq)]
pub enum NativeCommand {
    List,
    Read(u32),
    Set(u32, crate::device::Change),
    SetVerified(u32, crate::device::Change),
}
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct ObservedProps {
    pub volume: Option<f32>,
    pub mute: Option<bool>,
}
impl ObservedProps {
    pub fn matches(self, requested: crate::device::Change) -> bool {
        match requested {
            crate::device::Change::Volume(value) =>
                self.volume.is_some_and(|actual| actual.is_finite() && (actual-value).abs() <= 0.005),
            crate::device::Change::Mute(value) => self.mute == Some(value),
        }
    }
}
pub trait NodeController {
    fn list_nodes(&mut self) -> Result<Vec<u32>, i32>;
    fn set_node(&mut self, node: u32, change: crate::device::Change) -> Result<(), i32>;
    fn read_node(&mut self, _node: u32) -> Result<ObservedProps, i32> {
        Err(15) // observation not available
    }
}
pub fn parse_native(s: &str) -> Option<NativeCommand> {
    let mut parts = s.split_whitespace();
    match parts.next()? {
        "nodes" if parts.next().is_none() => Some(NativeCommand::List),
        "node" => {
            let node = parts.next()?.parse::<u32>().ok()?;
            let field = parts.next()?;
            if field == "read" {
                return if parts.next().is_none() {Some(NativeCommand::Read(node))} else {None};
            }
            let value = parts.next()?;
            let verify = match parts.next() {
                None => false,
                Some("verify") if parts.next().is_none() => true,
                _ => return None,
            };
            let change = match field {
                "gain" => {
                    let volume = value.parse::<f32>().ok()?;
                    if !volume.is_finite() || !(0.0..=1.0).contains(&volume) {return None;}
                    crate::device::Change::Volume(volume)
                },
                "mute" => crate::device::Change::Mute(match value {
                    "true" => true, "false" => false, _ => return None
                }),
                _ => return None,
            };
            Some(if verify {
                NativeCommand::SetVerified(node, change)
            } else {
                NativeCommand::Set(node, change)
            })
        }
        _ => None,
    }
}
/// Handles one line; native replies report protocol submission, never actual applied volume.
pub fn serve_one_native<R: BufRead, W: Write, T: NodeController>(
    r: &mut R, w: &mut W, engine: &mut Engine, native: &mut T
) -> io::Result<()> {
    use std::io::Read;
    let mut bytes = Vec::with_capacity(256);
    r.take((MAX_LINE+1) as u64).read_until(b'\n', &mut bytes)?;
    if bytes.len()>MAX_LINE || bytes.last()!=Some(&b'\n') {
        return w.write_all(b"ERR frame\n");
    }
    let s = match std::str::from_utf8(&bytes[..bytes.len()-1]) {
        Ok(s) => s, Err(_) => return w.write_all(b"ERR utf8\n")
    };
    if let Some(cmd) = parse_native(s) {
        return match cmd {
            NativeCommand::List => {
                let nodes = match native.list_nodes() {
                    Ok(nodes) => nodes,
                    Err(code) => return writeln!(w, "ERR native-{code}"),
                };
                write!(w, "OK streams")?;
                for id in nodes { write!(w, " {id}")?; }
                w.write_all(b"\n")
            }
            NativeCommand::Read(id) => match native.read_node(id) {
                Ok(props) => {
                    write!(w, "OK observed-props")?;
                    if let Some(v)=props.volume { write!(w, " volume={v:.6}")?; }
                    if let Some(v)=props.mute { write!(w, " mute={v}")?; }
                    w.write_all(b"\n")
                },
                Err(code) => writeln!(w, "ERR native-{code}"),
            },
            NativeCommand::Set(id, change) => match native.set_node(id, change) {
                Ok(()) => w.write_all(b"OK submitted-unverified\n"),
                Err(code) => writeln!(w, "ERR native-{code}"),
            },
            NativeCommand::SetVerified(id, change) => match native.set_node(id, change) {
                Err(code) => writeln!(w, "ERR native-{code}"),
                Ok(()) => match native.read_node(id) {
                    Ok(props) if props.matches(change) => w.write_all(b"OK observed-props\n"),
                    Ok(_) => w.write_all(b"ERR unverified-mismatch\n"),
                    Err(code) => writeln!(w, "ERR native-{code}"),
                },
            }
        };
    }
    // Invalid native commands must not be accepted as virtual-channel commands.
    if s=="nodes" || s.starts_with("nodes ") || s=="node" || s.starts_with("node ") {
        return w.write_all(b"ERR native-command\n");
    }
    serve_one(&mut &bytes[..], w, engine)
}
#[cfg(test)]
mod native_tests {
    use super::*;
    use crate::device::Change;
    struct Mock { last: Option<(u32,Change)> }
    impl NodeController for Mock {
        fn list_nodes(&mut self) -> Result<Vec<u32>,i32> { Ok(vec![5,8]) }
        fn set_node(&mut self, id:u32, change:Change)->Result<(),i32> {
            self.last=Some((id,change)); Ok(())
        }
    }
    #[test] fn parse_native_commands() {
        assert_eq!(parse_native("nodes"), Some(NativeCommand::List));
        assert_eq!(parse_native("node 5 gain 0.5"),Some(NativeCommand::Set(5,Change::Volume(0.5))));
        assert!(parse_native("node 5 gain NaN").is_none());
        assert!(parse_native("node 5 mute maybe").is_none());
        assert!(parse_native("node 5 gain 0.5 trailing").is_none());
        assert_eq!(parse_native("node 5 read"),Some(NativeCommand::Read(5)));
        assert_eq!(parse_native("node 5 mute false verify"),
                   Some(NativeCommand::SetVerified(5,Change::Mute(false))));
        assert!(parse_native("node 5 read extra").is_none());
    }
    #[test] fn native_roundtrip_mock() {
        let mut e=Engine::default();
        let mut mock=Mock{last:None};
        let mut out=Vec::new();
        serve_one_native(&mut &b"node 5 mute true\n"[..],&mut out,&mut e,&mut mock).unwrap();
        assert_eq!(out,b"OK submitted-unverified\n");
        assert_eq!(mock.last,Some((5,Change::Mute(true))));
    }
    #[test] fn native_list_mock() {
        let mut e=Engine::default();
        let mut mock=Mock{last:None};
        let mut out=Vec::new();
        serve_one_native(&mut &b"nodes\n"[..],&mut out,&mut e,&mut mock).unwrap();
        assert_eq!(out,b"OK streams 5 8\n");
    }

    #[test] fn transient_native_failure_reports_error() {
        struct Offline;
        impl NodeController for Offline {
            fn list_nodes(&mut self) -> Result<Vec<u32>,i32> { Err(21) }
            fn set_node(&mut self, _id:u32, _change:Change)->Result<(),i32> { Err(21) }
        }
        let mut e=Engine::default();
        let mut out=Vec::new();
        serve_one_native(&mut &b"nodes\n"[..],&mut out,&mut e,&mut Offline).unwrap();
        assert_eq!(out,b"ERR native-21\n");
        out.clear();
        serve_one_native(&mut &b"node 5 mute true\n"[..],&mut out,&mut e,&mut Offline).unwrap();
        assert_eq!(out,b"ERR native-21\n");
    }
    #[test] fn invalid_native_does_not_mutate_model() {
        let mut e=Engine::default();
        let mut mock=Mock{last:None};
        let mut out=Vec::new();
        serve_one_native(&mut &b"node 5 gain NaN\n"[..],&mut out,&mut e,&mut mock).unwrap();
        assert_eq!(out,b"ERR native-command\n");
        assert!(mock.last.is_none());
    }
}

#[cfg(test)]
mod confirmation_tests {
    use super::*;
    use crate::device::Change;
    struct ObservingMock { observed: ObservedProps, reads: usize, writes: usize }
    impl NodeController for ObservingMock {
        fn list_nodes(&mut self) -> Result<Vec<u32>,i32> {Ok(vec![42])}
        fn set_node(&mut self, _id:u32, _change:Change)->Result<(),i32> {
            self.writes+=1; Ok(())
        }
        fn read_node(&mut self, _id:u32)->Result<ObservedProps,i32> {
            self.reads+=1; Ok(self.observed)
        }
    }
    fn send(mock:&mut ObservingMock, cmd:&str)->String {
        let mut engine=Engine::default();
        let mut out=Vec::new();
        let msg=format!("{cmd}\n");
        serve_one_native(&mut msg.as_bytes(),&mut out,&mut engine,mock).unwrap();
        String::from_utf8(out).unwrap()
    }
    #[test] fn observes_without_writing() {
        let mut m=ObservingMock{observed:ObservedProps{volume:Some(0.25),mute:Some(false)},reads:0,writes:0};
        assert_eq!(send(&mut m,"node 42 read"),"OK observed-props volume=0.250000 mute=false\n");
        assert_eq!((m.reads,m.writes),(1,0));
    }
    #[test] fn rejects_mismatched_volume() {
        let mut m=ObservingMock{observed:ObservedProps{volume:Some(0.1),mute:None},reads:0,writes:0};
        assert_eq!(send(&mut m,"node 42 gain 0.75 verify"),"ERR unverified-mismatch\n");
        assert_eq!((m.reads,m.writes),(1,1));
    }
    #[test] fn confirms_matching_mute_only_when_observed() {
        let mut m=ObservingMock{observed:ObservedProps{volume:None,mute:Some(true)},reads:0,writes:0};
        assert_eq!(send(&mut m,"node 42 mute true verify"),"OK observed-props\n");
        assert_eq!(send(&mut m,"node 42 gain 0.5 verify"),"ERR unverified-mismatch\n");
    }
    #[test] fn no_observation_never_confirms() {
        assert!(!ObservedProps::default().matches(Change::Mute(false)));
        assert!(!ObservedProps::default().matches(Change::Volume(0.0)));
        assert!(!ObservedProps{volume:Some(f32::NAN),mute:None}.matches(Change::Volume(0.5)));
    }
}
