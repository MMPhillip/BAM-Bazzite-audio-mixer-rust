//! Durable visual-control state, independent of PipeWire's live graph.
//! Values in this module are UI preferences until connected to DSP callbacks.
//! The ratio remains positive while either linked fader reaches zero.
use std::{collections::BTreeMap,fs::{self,File,OpenOptions},io::{self,Write},path::Path};

#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Fader { Monitor, Stream }
#[derive(Debug,Clone,PartialEq)]
pub struct ChannelControls {
    pub monitor:f32,
    pub stream:f32,
    pub linked:bool,
    pub ratio:f32,
    pub stream_enabled:bool,
}
impl Default for ChannelControls {
    fn default()->Self {
        Self {monitor:1.0,stream:1.0,linked:false,ratio:1.0,stream_enabled:true}
    }
}
impl ChannelControls {
    pub fn set_linked(&mut self, linked:bool) {
        if linked && self.monitor>0.00001 && self.stream>0.00001 {
            self.ratio=(self.monitor/self.stream).clamp(0.001,1000.);
        }
        self.linked=linked;
    }
    pub fn set_fader(&mut self, bus:Fader, value:f32) {
        if !value.is_finite() {return;}
        let value=value.clamp(0.,1.);
        if !self.linked {
            match bus {
                Fader::Monitor=>self.monitor=value,
                Fader::Stream=>self.stream=value,
            }
        } else {
            // The ratio is never divided by zero. In particular, starting
            // from 0/0 and increasing EITHER fader resurrects both volumes.
            let ratio=self.ratio.clamp(0.001,1000.);
            match bus {
                Fader::Monitor=>{
                    self.monitor=value.min(ratio);
                    self.stream=self.monitor/ratio;
                },
                Fader::Stream=>{
                    self.stream=value.min(1./ratio);
                    self.monitor=self.stream*ratio;
                }
            }
        }
    }
    pub fn valid(&self)->bool {
        [self.monitor,self.stream].into_iter().all(|v|v.is_finite()&&(0.0..=1.0).contains(&v))
        && self.ratio.is_finite() && (0.001..=1000.).contains(&self.ratio)
    }
}
#[derive(Debug,Clone)]
pub struct UiSettings {
    pub channels:BTreeMap<u64,ChannelControls>,
    pub master_monitor:f32,
    pub master_stream:f32,
}
impl Default for UiSettings {
    fn default()->Self {
        Self{channels:BTreeMap::new(),master_monitor:1.0,master_stream:1.0}
    }
}
impl UiSettings {
    pub fn channel_mut(&mut self,id:u64)->&mut ChannelControls {
        self.channels.entry(id).or_default()
    }
    pub fn load(path:&Path)->io::Result<Self> {
        let data=match fs::read_to_string(path){
            Ok(v)=>v,
            Err(error) if error.kind()==io::ErrorKind::NotFound=>return Ok(Self::default()),
            Err(error)=>return Err(error),
        };
        if data.len()>128*1024 {return Err(io::Error::new(io::ErrorKind::InvalidData,"settings exceed 128 KiB"));}
        let mut lines=data.lines();
        if lines.next()!=Some("BAM-UI-CONTROLS-1") {
            return Err(io::Error::new(io::ErrorKind::InvalidData,"unknown UI state version"));
        }
        let mut settings=Self::default();
        let mut seen_master=false;
        for line in lines {
            let parts:Vec<_>=line.split('\t').collect();
            match parts.as_slice() {
                ["M",monitor,stream] if !seen_master => {
                    settings.master_monitor=parse_fader(monitor)?;
                    settings.master_stream=parse_fader(stream)?;
                    seen_master=true;
                },
                ["C",id,m,s,linked,ratio,enabled]=>{
                    let id=id.parse::<u64>().map_err(|_|invalid("bad channel ID"))?;
                    if id==0 || settings.channels.contains_key(&id){return Err(invalid("duplicate channel ID"));}
                    let controls=ChannelControls {
                        monitor:parse_fader(m)?,
                        stream:parse_fader(s)?,
                        linked:parse_flag(linked)?,
                        ratio:ratio.parse::<f32>().map_err(|_|invalid("invalid ratio"))?,
                        stream_enabled:parse_flag(enabled)?,
                    };
                    if !controls.valid() {return Err(invalid("channel settings outside limits"));}
                    settings.channels.insert(id,controls);
                },
                _=>return Err(invalid("malformed UI controls record")),
            }
        }
        if !seen_master {return Err(invalid("missing UI master levels"));}
        Ok(settings)
    }
    pub fn save(&self,path:&Path)->io::Result<()> {
        let dir=path.parent().ok_or_else(||invalid("settings path has no parent"))?;
        fs::create_dir_all(dir)?;
        let mut content=format!("BAM-UI-CONTROLS-1\nM\t{}\t{}\n",self.master_monitor,self.master_stream);
        if !(0.0..=1.0).contains(&self.master_monitor)
            || !(0.0..=1.0).contains(&self.master_stream) {return Err(invalid("invalid master level"));}
        for (id,c) in &self.channels {
            if !c.valid(){return Err(invalid("invalid channel controls"));}
            content.push_str(&format!("C\t{}\t{}\t{}\t{}\t{}\t{}\n",
                id,c.monitor,c.stream,u8::from(c.linked),c.ratio,u8::from(c.stream_enabled)));
        }
        if content.len()>128*1024 {return Err(invalid("UI settings too large"));}
        let tmp=dir.join(".ui-controls-v1.tmp");
        let mut opts=OpenOptions::new();opts.write(true).create_new(true);
        #[cfg(unix)] {
            use std::os::unix::fs::OpenOptionsExt;
            opts.mode(0o600);
        }
        let mut f=opts.open(&tmp)?;
        if let Err(e)=f.write_all(content.as_bytes()).and_then(|_|f.sync_all())
            .and_then(|_|fs::rename(&tmp,path)) {
            let _=fs::remove_file(&tmp);
            return Err(e);
        }
        File::open(dir)?.sync_all()?;
        Ok(())
    }
}
fn invalid(message:&'static str)->io::Error {io::Error::new(io::ErrorKind::InvalidData,message)}
fn parse_fader(value:&str)->io::Result<f32> {
    let v=value.parse::<f32>().map_err(|_|invalid("invalid fader"))?;
    if !v.is_finite() || !(0.0..=1.0).contains(&v) {return Err(invalid("fader outside limits"));}
    Ok(v)
}
fn parse_flag(value:&str)->io::Result<bool>{
    match value {"0"=>Ok(false),"1"=>Ok(true),_=>Err(invalid("invalid flag"))}
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn linked_zero_recovers_from_either_fader() {
        let mut c=ChannelControls{monitor:0.8,stream:0.4,..Default::default()};
        c.set_linked(true);assert_eq!(c.ratio,2.);
        c.set_fader(Fader::Monitor,0.);
        assert_eq!((c.monitor,c.stream),(0.,0.));
        c.set_fader(Fader::Stream,0.25);
        assert_eq!((c.monitor,c.stream),(0.5,0.25));
        c.set_fader(Fader::Stream,0.);
        c.set_fader(Fader::Monitor,0.6);
        assert!((c.stream-0.3).abs()<1e-6);
        assert_eq!(c.ratio,2.);
    }
    #[test] fn separate_and_excluded_stream_never_changes_monitor() {
        let mut c=ChannelControls::default();
        c.set_fader(Fader::Monitor,0.72);
        c.stream_enabled=false;
        c.set_fader(Fader::Stream,0.13);
        assert_eq!(c.monitor,0.72);
        assert_eq!(c.stream,0.13);
    }
    #[test] fn invalid_values_are_rejected() {
        let mut c=ChannelControls::default();
        c.set_fader(Fader::Stream,f32::NAN);
        assert_eq!(c.stream,1.);
        assert!(parse_fader("NaN").is_err());
        assert!(parse_flag("true").is_err());
    }
    #[test] fn save_and_reload_preserves_channel_settings(){
        let root=std::env::temp_dir().join(format!("bam-ui-settings-{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&root).unwrap();
        let file=root.join("controls");
        let mut settings=UiSettings::default();
        let c=settings.channel_mut(42);
        c.monitor=0.8;c.stream=0.4;c.set_linked(true);c.stream_enabled=false;
        settings.master_stream=0.9;
        settings.save(&file).unwrap();
        let restored=UiSettings::load(&file).unwrap();
        assert_eq!(restored.channels[&42],settings.channels[&42]);
        assert_eq!(restored.master_stream,0.9);
        fs::remove_dir_all(root).unwrap();
    }
}