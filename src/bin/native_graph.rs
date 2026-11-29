//! Read-only native PipeWire graph events in Rust; never changes routing.
//! Use BAM_NATIVE_GRAPH_LOG=1 to display every playback-to-sink connection.
//! Link confirmation requires actual registry links, not metadata requests.
use bam_core::{engine::Engine,graph::Node,link_state::{Link,LinkState}};
use pipewire as pw;
use std::{cell::RefCell,rc::Rc};

fn classify(id:u32,get:impl Fn(&str)->Option<String>)->Node {
    Node {
        id,
        name:get("node.name").unwrap_or_default(),
        class:get("media.class").unwrap_or_default(),
        application:get("application.id")
            .or_else(||get("application.process.binary"))
            .or_else(||get("application.name"))
            .unwrap_or_default(),
    }
}
fn link_from_props(id:u32,get:impl Fn(&str)->Option<String>)->Option<Link> {
    let output_node=get("link.output.node")?.parse::<u32>().ok()?;
    let input_node=get("link.input.node")?.parse::<u32>().ok()?;
    if output_node==u32::MAX || input_node==u32::MAX {return None;}
    Some(Link{id,output_node,input_node})
}
fn is_bam_sink(node:&Node)->bool {
    node.class=="Audio/Sink" && node.name.starts_with("BAM_channel_") &&
    node.name.len()=="BAM_channel_".len()+16 &&
    node.name["BAM_channel_".len()..].bytes().all(|b|b.is_ascii_hexdigit())
}
fn run()->Result<(),Box<dyn std::error::Error>> {
    pw::init();
    let mainloop=pw::main_loop::MainLoopBox::new(None)?;
    let context=pw::context::ContextBox::new(&mainloop.loop_(),None)?;
    let core=context.connect(None)?;
    let registry=core.get_registry()?;
    let graph=Rc::new(RefCell::new(Engine::default()));
    let state=Rc::new(RefCell::new(LinkState::default()));
    let added_graph=Rc::clone(&graph);
    let removed_graph=Rc::clone(&graph);
    let added_links=Rc::clone(&state);
    let removed_links=Rc::clone(&state);
    let _listener=registry
        .add_listener_local()
        .global(move |object| {
            match object.type_ {
                pw::types::ObjectType::Node => {
                    let node=classify(object.id,|key|
                        object.props.as_ref().and_then(|props|props.get(key))
                            .map(str::to_owned));
                    if is_bam_sink(&node) {
                        if let Err(error)=added_links.borrow_mut()
                            .observe_sink(node.name.clone(),node.id) {
                            eprintln!("BAM observed conflicting sink identity: {error:?}");
                        }
                    }
                    let mut engine=added_graph.borrow_mut();
                    if engine.upsert(node.clone()) {
                        println!("node-observed id={} class={:?} name={:?} application={:?}",
                            node.id,node.class,node.name,node.application);
                    }
                }
                pw::types::ObjectType::Link => {
                    let link=link_from_props(object.id,|key|
                        object.props.as_ref().and_then(|props|props.get(key))
                            .map(str::to_owned));
                    if let Some(link)=link {
                        let mut links=added_links.borrow_mut();
                        if links.observe_link(link.clone()) {
                            println!("link-observed id={} output={} input={} revision={}",
                                link.id,link.output_node,link.input_node,links.revision());
                        }
                    }
                }
                _ => {}
            }
        })
        .global_remove(move |id| {
            let mut state=removed_links.borrow_mut();
            if state.remove_link(id) {
                println!("link-removed id={} revision={}",id,state.revision());
            }
            if state.remove_sink(id) {
                println!("bam-sink-removed id={} revision={}",id,state.revision());
            }
            if removed_graph.borrow_mut().remove(id) {
                println!("node-removed id={id}");
            }
        })
        .register();
    eprintln!("BAM native graph observer: read-only, no changes to audio routing.");
    mainloop.run();
    Ok(())
}
fn main(){
    if let Err(error)=run(){
        eprintln!("BAM native observer error: {error}");
        std::process::exit(1);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn app_id_preferred_over_friendly_name() {
        let node=classify(8,|key|match key {
            "application.id"=>Some("org.example.Player".into()),
            "application.name"=>Some("Friendly Player".into()),
            _=>None
        });
        assert_eq!(node.application,"org.example.Player");
    }
    #[test]
    fn classifies_link_from_pipewire_node_properties(){
        let link=link_from_props(40,|key|match key {
            "link.output.node"=>Some("12".into()),
            "link.input.node"=>Some("35".into()),
            _=>None
        }).unwrap();
        assert_eq!(link,Link{id:40,output_node:12,input_node:35});
        assert!(link_from_props(40,|_|Some("invalid".into())).is_none());
    }
    #[test]
    fn only_machine_named_audio_sinks_enter_managed_graph(){
        let sink=Node{id:12,name:"BAM_channel_0000000000000001".into(),
            class:"Audio/Sink".into(),application:String::new()};
        assert!(is_bam_sink(&sink));
        assert!(!is_bam_sink(&Node{class:"Stream/Output/Audio".into(),..sink.clone()}));
        assert!(!is_bam_sink(&Node{name:"alsa_output.pci".into(),..sink}));
    }
}
