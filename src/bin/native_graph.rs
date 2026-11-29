//! Read-only PipeWire registry probe: real native subscriptions in Rust.
//! `cargo run --features native --bin bam-native-graph`
//! Does NOT alter device defaults, create/remove sinks, route streams or replace BAM.
//! Intended as a building block for the future event-driven native controller.
use bam_core::{engine::Engine,graph::Node};
use pipewire as pw;
use std::{cell::RefCell,rc::Rc};

fn classify(
    id:u32,
    get:impl Fn(&str)->Option<String>,
)->Node {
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
fn run()->Result<(),Box<dyn std::error::Error>> {
    pw::init();
    let mainloop=pw::main_loop::MainLoopBox::new(None)?;
    let context=pw::context::ContextBox::new(&mainloop.loop_(),None)?;
    let core=context.connect(None)?;
    let registry=core.get_registry()?;
    let state=Rc::new(RefCell::new(Engine::default()));
    let added=Rc::clone(&state);
    let removed=Rc::clone(&state);
    let _listener=registry
        .add_listener_local()
        .global(move |object| {
            if object.type_ != pw::types::ObjectType::Node {return;}
            let node=classify(object.id,|key|{
                object.props.as_ref().and_then(|props|props.get(key))
                    .map(str::to_owned)
            });
            // Registry notifications may repeat. Only emit on actual changes.
            let mut engine=added.borrow_mut();
            if engine.upsert(node.clone()) {
                println!("node-added-or-updated id={} class={:?} name={:?} application={:?}",
                    node.id,node.class,node.name,node.application);
            }
        })
        .global_remove(move |id| {
            if removed.borrow_mut().remove(id) {
                println!("node-removed id={}",id);
            }
        })
        .register();
    eprintln!("BAM native PipeWire observer: read-only. Ctrl+C to exit.");
    mainloop.run();
    Ok(())
}
fn main(){
    if let Err(error)=run(){eprintln!("BAM native observer error: {error}");std::process::exit(1);}
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn node_fallbacks_are_stable(){
        let node=classify(10,|k|match k{
            "node.name"=>Some("playback".into()),
            "media.class"=>Some("Stream/Output/Audio".into()),
            "application.process.binary"=>Some("zen".into()),
            _=>None
        });
        assert_eq!(node.application,"zen");
        assert_eq!(node.id,10);
        assert_eq!(node.class,"Stream/Output/Audio");
    }
    #[test]
    fn explicit_app_id_precedes_unstable_app_title(){
        let node=classify(8,|key|match key{
            "application.id"=>Some("org.example.Player".into()),
            "application.name"=>Some("Friendly Player".into()),
            _=>None
        });
        assert_eq!(node.application,"org.example.Player");
    }
}
