//! CI-only proof of native PipeWire routing *after* a stream exists.
//! Requires an isolated test playback node and a test BAM sink.
//! This is NOT an installed routing daemon and MUST NOT run on a user session.
//! No subprocesses, global defaults, shell commands, or Python in this binary.
use bam_core::{
    link_state::{Link,LinkState},
    native_target::TargetMetadata,
};
use pipewire as pw;
use std::{cell::RefCell,rc::Rc};

const APP:&str="org.bam.Test";
const STREAM:&str="bam-ci-secondary-stream";
const SINK:&str="BAM_channel_0000000000000001";

#[derive(Default)]
struct Observer {
    metadata:Option<TargetMetadata>,
    stream:Option<u32>,
    sink:Option<u32>,
    conflicting_sink:bool,
    submitted:bool,
    confirmed:bool,
    links:LinkState,
}
impl Observer {
    fn request(&mut self) {
        if self.submitted || self.conflicting_sink || self.sink.is_none() {return;}
        if let (Some(metadata),Some(source))=(self.metadata.as_ref(),self.stream) {
            if let Err(error)=metadata.submit_target(source,SINK) {
                eprintln!("ERR metadata target submission: {error:?}");
                return;
            }
            self.submitted=true;
            eprintln!("BAM native metadata target submitted stream={source} sink={SINK}");
        }
    }
    fn check(&mut self)->bool {
        let Some(source)=self.stream else {return false};
        if !self.submitted || self.conflicting_sink {return false;}
        if self.links.confirms(source,SINK) {
            self.confirmed=true;
            println!("OK native-route-confirmed stream={source} sink={SINK}");
            return true;
        }
        false
    }
}
fn run()->Result<(),Box<dyn std::error::Error>> {
    pw::init();
    let mainloop=pw::main_loop::MainLoopRc::new(None)?;
    let context=pw::context::ContextRc::new(&mainloop,None)?;
    let core=context.connect_rc(None)?;
    let registry=core.get_registry_rc()?;
    let observer=Rc::new(RefCell::new(Observer::default()));
    let on_add=Rc::clone(&observer);
    let on_remove=Rc::clone(&observer);
    let bind_registry=registry.clone();
    let loop_add=mainloop.clone();
    let _listener=registry.add_listener_local()
        .global(move |object| {
            match object.type_ {
                pw::types::ObjectType::Metadata => {
                    eprintln!("BAM route metadata id={} name={:?} props={:?}",
                        object.id,object.props.as_ref().and_then(|p|p.get("metadata.name")),object.props);
                    if object.props.as_ref().and_then(|p|p.get("metadata.name")) != Some("default") {
                        return;
                    }
                    match bind_registry.bind::<pw::metadata::Metadata,_>(object) {
                        Ok(metadata) => {
                            let mut state=on_add.borrow_mut();
                            state.metadata=Some(TargetMetadata::from_verified_default(metadata));
                            state.request();
                        }
                        Err(error) =>eprintln!("ERR binding default metadata: {error:?}"),
                    }
                }
                pw::types::ObjectType::Node => {
                    let class=object.props.as_ref().and_then(|p|p.get("media.class"));
                    let name=object.props.as_ref().and_then(|p|p.get("node.name"));
                    if class==Some("Audio/Sink") && name==Some(SINK) {
                        let mut state=on_add.borrow_mut();
                        if state.sink.is_some_and(|other|other!=object.id) {
                            state.conflicting_sink=true;
                            eprintln!("ERR duplicate BAM sink identity");
                            return;
                        }
                        state.sink=Some(object.id);
                        eprintln!("BAM route destination observed sink={}",object.id);
                        if let Err(error)=state.links.observe_sink(SINK.to_owned(),object.id) {
                            state.conflicting_sink=true;
                            eprintln!("ERR ambiguous BAM sink: {error:?}");
                            return;
                        }
                        state.request();
                    } else if class==Some("Stream/Output/Audio")
                        && name==Some(STREAM)
                        && (
                            object.props.as_ref().and_then(|p|p.get("application.id"))==Some(APP)
                            || object.props.as_ref().and_then(|p|p.get("application.name"))
                                ==Some("BAM isolated routing validation")
                        ) {
                        let mut state=on_add.borrow_mut();
                        if state.stream.is_some_and(|other|other!=object.id) {
                            eprintln!("ERR duplicate test application stream");
                            state.conflicting_sink=true;
                            return;
                        }
                        state.stream=Some(object.id);
                        eprintln!("BAM route source observed stream={}",object.id);
                        state.request();
                    } else if name==Some(STREAM) {
                        eprintln!("BAM route source rejected id={} class={class:?} application_id={:?} application_name={:?}",
                            object.id,
                            object.props.as_ref().and_then(|p|p.get("application.id")),
                            object.props.as_ref().and_then(|p|p.get("application.name")));
                    }
                }
                pw::types::ObjectType::Link => {
                    let get=|key|object.props.as_ref().and_then(|p|p.get(key));
                    let (Some(output),Some(input))=(get("link.output.node"),get("link.input.node"))
                    else {return};
                    let (Ok(output_node),Ok(input_node))=(output.parse(),input.parse())
                    else {return};
                    let mut state=on_add.borrow_mut();
                    state.links.observe_link(Link{id:object.id,output_node,input_node});
                    if state.check(){loop_add.quit();}
                }
                _=>{}
            }
        })
        .global_remove(move |id| {
            let mut state=on_remove.borrow_mut();
            state.links.remove_link(id);
            state.links.remove_sink(id);
            if state.sink==Some(id) {state.sink=None;}
            if state.stream==Some(id) {
                state.stream=None;
                state.submitted=false;
            }
        })
        .register();
    eprintln!("BAM native routing demo armed: verified test stream only; no defaults");
    mainloop.run();
    if !observer.borrow().confirmed {
        return Err("PipeWire exited without verified audio routing".into());
    }
    Ok(())
}
fn main(){
    if let Err(error)=run(){
        eprintln!("BAM native route smoke failure: {error}");
        std::process::exit(1);
    }
}
