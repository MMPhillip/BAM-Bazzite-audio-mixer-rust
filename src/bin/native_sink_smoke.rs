//! Isolated CI-only native PipeWire sink lifecycle probe.
//! Does not change the default output, attach hardware, or alter legacy BAM.
use bam_core::native_sinks::NativeSinks;
use pipewire as pw;

fn run()->Result<(),Box<dyn std::error::Error>> {
    pw::init();
    let mainloop=pw::main_loop::MainLoopBox::new(None)?;
    let context=pw::context::ContextBox::new(&mainloop.loop_(),None)?;
    let core=context.connect(None)?;
    let mut sinks=NativeSinks::new(core);
    sinks.create_pending(1,"BAM_channel_0000000000000001","Música")
        .map_err(|err| format!("native sink provisioning failed: {err:?}"))?;
    if std::env::args().skip(1).any(|arg|arg=="--route-demo") {
        sinks.create_pending(2,"BAM_channel_0000000000000002","Origem inicial")
            .map_err(|err| format!("second sink provisioning failed: {err:?}"))?;
    }
    println!("BAM sink request issued; inspect server graph to confirm");
    mainloop.run();
    Ok(())
}
fn main(){
    if let Err(error)=run(){eprintln!("BAM native sink smoke failed: {error}");std::process::exit(1);}
}
