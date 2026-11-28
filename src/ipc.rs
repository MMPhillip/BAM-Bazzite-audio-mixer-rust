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
