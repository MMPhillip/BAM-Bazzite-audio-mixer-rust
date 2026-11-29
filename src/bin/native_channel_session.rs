//! Opt-in Rust-only native channel controller (staging).
//! Loads channel IDs and app assignments from a versioned Rust snapshot,
//! owns the virtual sinks, observes WirePlumber/PipeWire events and reconciles
//! running application streams without Python, polling pactl or changing the
//! desktop's output default. No HTTP or shell commands in this binary.
//! This is NOT the installed BAM and has no UI or dual-bus PCM processing.
//!
//! The staging guard deliberately prevents accidental activation in the user's
//! normal desktop session. It is only exercised with private PipeWire sockets.
use bam_core::{
    channel_registry::Registry,
    channel_storage::ChannelStore,
    native_channel_plan::{NativeChannelPlan,ObservedStream},
    native_sinks::NativeSinks,
    native_target::TargetMetadata,
    link_state::Link,
};
use pipewire as pw;
use std::{
    cell::RefCell,
    collections::{BTreeMap,BTreeSet},
    path::PathBuf,
    rc::Rc,
};

struct LiveSession {
    plan:NativeChannelPlan,
    metadata:Option<TargetMetadata>,
    metadata_id:Option<u32>,
    streams:BTreeMap<u32,(u64,String)>,
    announced:BTreeSet<(u32,u64)>,
    bad_sink:bool,
}
impl LiveSession {
    fn new(registry:Registry)->Self {
        Self {plan:NativeChannelPlan::new(registry),metadata:None,
            metadata_id:None,streams:BTreeMap::new(),
            announced:BTreeSet::new(),bad_sink:false}
    }
    fn recognize_app(&self,object:&pw::registry::GlobalObject<&pw::spa::utils::dict::DictRef>)
        ->Option<String> {
        let props=object.props.as_ref()?;
        for key in ["application.id","application.process.binary","application.name"] {
            if let Some(value)=props.get(key) {
                if self.plan.registry().owner(value).is_some() {
                    return Some(value.to_string());
                }
            }
        }
        None
    }
    fn reconcile(&mut self) {
        if self.bad_sink {return;}
        let intents=self.plan.reconcile();
        if let Some(metadata)=self.metadata.as_ref() {
            for intent in intents {
                if metadata.submit_target(intent.node_id,&intent.destination).is_ok() {
                    let id=intent.node_id;
                    let target=intent.destination.clone();
                    if self.plan.mark_submitted(intent) {
                        eprintln!("BAM session route-submitted stream={id} sink={target}");
                    }
                }
            }
        }
        for (&id,(generation,app)) in &self.streams {
            if self.plan.verified(id) && self.announced.insert((id,*generation)) {
                let target=self.plan.registry().owner(app)
                    .and_then(|channel|self.plan.registry().channel(channel))
                    .map(|channel|channel.sink_name.as_str())
                    .unwrap_or_default();
                println!("OK native-session-route-confirmed stream={id} app={app} sink={target} generation={generation}");
            } else if !self.plan.verified(id) {
                self.announced.remove(&(id,*generation));
            }
        }
    }
    fn remove(&mut self,id:u32) {
        if self.metadata_id==Some(id) {
            self.metadata=None;
            self.metadata_id=None;
            self.plan.clear_pending();
            eprintln!("BAM session default metadata disappeared");
        }
        self.plan.remove_global(id);
        if let Some((generation,_))=self.streams.remove(&id) {
            self.announced.remove(&(id,generation));
            eprintln!("BAM session stream removed id={id}");
        }
        self.reconcile();
    }
}
fn run()->Result<(),Box<dyn std::error::Error>> {
    let args:Vec<String>=std::env::args().skip(1).collect();
    if args.len()!=3 || args[1]!="--state-dir"
        || (args[0]!="--staging-only" && args[0]!="--experimental-user-session") {
        return Err("Usage: bam-native-channel-session [--staging-only|--experimental-user-session] --state-dir <private-dir>".into());
    }
    if unsafe { libc::geteuid() } == 0 {
        return Err("Refusing to access desktop PipeWire as root".into());
    }
    let xdg=std::env::var("XDG_RUNTIME_DIR")?;
    if args[0]=="--staging-only" {
        let runtime=std::env::var("PIPEWIRE_RUNTIME_DIR")?;
        // The CI-only mode is pinned to private PipeWire socket paths.
        if std::env::var("BAM_NATIVE_STAGING_ONLY").ok().as_deref()!=Some("1")
            || runtime!=xdg || !runtime.contains("bam-native-") {
            return Err("Refusing non-isolated PipeWire: staging guard failed".into());
        }
    } else {
        // Real-session alpha requires a second, conspicuous opt-in.
        // No system service installation or device-default change is used.
        // WARNING: existing apps listed in the snapshot may be rerouted to
        // silent virtual sinks; use only with the provided alpha launcher.
        if std::env::var("BAM_NATIVE_EXPERIMENTAL_USER_SESSION").ok().as_deref()
                !=Some("I_ACCEPT_TEMPORARY_AUDIO_ROUTING")
            || std::env::var_os("PIPEWIRE_RUNTIME_DIR").is_some_and(|path|
                path!=std::ffi::OsStr::new(&xdg))
            || std::env::var("PIPEWIRE_REMOTE").ok().as_deref().is_some_and(|remote|
                remote!="pipewire-0") {
            return Err("Refusing real PipeWire session without explicit alpha opt-in".into());
        }
    }
    let state_dir=PathBuf::from(&args[2]);
    let registry=ChannelStore::new(&state_dir).load()?
        .ok_or("Missing versioned channels-v1.bam snapshot")?;
    if registry.channels().next().is_none() {
        return Err("Refusing to run with zero configured channels".into());
    }
    pw::init();
    let mainloop=pw::main_loop::MainLoopRc::new(None)?;
    let context=pw::context::ContextRc::new(&mainloop,None)?;
    let core=context.connect_rc(None)?;
    let pw_registry=core.get_registry_rc()?;
    // A second Core owns the virtual sink proxies throughout this process.
    // Only this client's sink objects are destroyed on shutdown.
    let sink_context=pw::context::ContextBox::new(&mainloop.loop_(),None)?;
    let sink_core=sink_context.connect(None)?;
    let mut sinks=NativeSinks::new(sink_core);
    for ch in registry.channels() {
        sinks.create_pending(ch.id,&ch.sink_name,&ch.title)
            .map_err(|e|format!("Could not provision channel {}: {e:?}",ch.id))?;
    }

    let session=Rc::new(RefCell::new(LiveSession::new(registry)));
    let on_add=session.clone();
    let on_remove=session.clone();
    let bind_registry=pw_registry.clone();
    let _listener=pw_registry.add_listener_local()
        .global(move |object| {
            let props=object.props.as_ref();
            match object.type_ {
                pw::types::ObjectType::Metadata => {
                    if props.and_then(|p|p.get("metadata.name"))!=Some("default"){return;}
                    match bind_registry.bind::<pw::metadata::Metadata,_>(object) {
                        Ok(metadata)=>{
                            let mut state=on_add.borrow_mut();
                            state.metadata_id=Some(object.id);
                            state.metadata=Some(TargetMetadata::from_verified_default(metadata));
                            state.plan.clear_pending();
                            state.reconcile();
                        },
                        Err(e)=>eprintln!("BAM session cannot bind default metadata: {e:?}"),
                    }
                }
                pw::types::ObjectType::Node => {
                    let class=props.and_then(|p|p.get("media.class"));
                    let name=props.and_then(|p|p.get("node.name"));
                    if class==Some("Audio/Sink") {
                        if let Some(name)=name {
                            // Match only channels explicitly created by this
                            // session. An unexpected duplicate name is fatal
                            // to routing: fail closed rather than guessing.
                            let mut state=on_add.borrow_mut();
                            if state.plan.registry().channels().any(|ch|ch.sink_name==name) {
                                if let Err(error)=state.plan.observe_owned_sink(object.id,name) {
                                    state.bad_sink=true;
                                    eprintln!("BAM session conflicting sink identity: {error:?}");
                                } else {
                                    eprintln!("BAM session sink-observed id={} name={name}",object.id);
                                    state.reconcile();
                                }
                            }
                        }
                    } else if class==Some("Stream/Output/Audio") {
                        let mut state=on_add.borrow_mut();
                        let Some(app)=state.recognize_app(object) else {return;};
                        let Some(serial)=props.and_then(|p|p.get("object.serial"))
                            .and_then(|s|s.parse::<u64>().ok()) else {
                                eprintln!("BAM session skipped stream lacking object.serial id={}",object.id);
                                return;
                            };
                        state.plan.observe_stream(ObservedStream{
                            node_id:object.id,generation:serial,application:app.clone()
                        });
                        state.streams.insert(object.id,(serial,app.clone()));
                        eprintln!("BAM session stream-observed id={} app={app}",object.id);
                        state.reconcile();
                    }
                }
                pw::types::ObjectType::Link => {
                    let get=|key|props.and_then(|p|p.get(key));
                    let (Some(output),Some(input))=(get("link.output.node"),get("link.input.node"))
                    else {return};
                    let (Ok(output_node),Ok(input_node))=(output.parse(),input.parse())
                    else {return};
                    let mut state=on_add.borrow_mut();
                    state.plan.observe_link(Link{id:object.id,output_node,input_node});
                    state.reconcile();
                }
                _=>{}
            }
        })
        .global_remove(move |id|on_remove.borrow_mut().remove(id))
        .register();
    eprintln!("BAM native channel session armed: {} outputs, mode={}",
        sinks.local_channel_ids().len(),args[0]);
    mainloop.run();
    Ok(())
}
fn main() {
    if let Err(error)=run() {
        eprintln!("BAM native session error: {error}");
        std::process::exit(1);
    }
}
