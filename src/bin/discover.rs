//! Read-only native PipeWire registry probe. Ctrl+C exits.
use bam_core::graph::{Graph, Node};
use pipewire as pw;
use std::{cell::RefCell, rc::Rc};
fn main() -> Result<(), Box<dyn std::error::Error>> {
    pw::init();
    let mainloop = pw::main_loop::MainLoopBox::new(None)?;
    let context = pw::context::ContextBox::new(&mainloop.loop_(),None)?;
    let core = context.connect(None)?;
    let registry = core.get_registry()?;
    let graph = Rc::new(RefCell::new(Graph::default()));
    let added = graph.clone();
    let removed = graph.clone();
    let _listener = registry.add_listener_local()
        .global(move |global| {
            if global.type_ != pw::types::ObjectType::Node { return; }
            let Some(props) = global.props else { return; };
            let class = props.get("media.class").unwrap_or("");
            if !matches!(class, "Audio/Sink" | "Audio/Source" | "Stream/Output/Audio" | "Stream/Input/Audio" | "Audio/Duplex") { return; }
            let node = Node { id: global.id, name: props.get("node.name").unwrap_or("").into(), class: class.into(), application: props.get("application.name").unwrap_or("").into() };
            if added.borrow_mut().upsert(node.clone()) { println!("+ {:?}", node); }
        })
        .global_remove(move |id| { if removed.borrow_mut().remove(id) { println!("- {}", id); } })
        .register();
    mainloop.run();
    Ok(())
}
